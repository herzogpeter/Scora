"""Small opt-in local comparisons. Neither route writes a project or starts a job."""

import json
from collections import Counter
from pathlib import Path

import numpy as np
from pydantic import Field, model_validator
from scipy.io import wavfile

from .audio import SR
from .audition import plan
from .ensemble import EnsembleScore, Identifier, Midi, Record, Text
from .ensemble_export import PPQ, _drums, _performed
from .phrase_evidence import _edges


class Passage(Record):
    score: EnsembleScore
    index: int = Field(ge=0)
    count: int = Field(ge=1, le=2)

    @property
    def bars(self):
        return self.score.bars[self.index : self.index + self.count]

    @model_validator(mode="after")
    def within_limits(self):
        if not self.score.audio or len(self.bars) != self.count:
            raise ValueError("Choose one or two recorded bars.")
        if self.bars[-1].end - self.bars[0].start > 12:
            raise ValueError("Choose a passage lasting up to 12 seconds.")
        if sum(len(b.notes) for b in self.bars) > 128:
            raise ValueError("Review up to 128 written notes at a time.")
        return self


class Opinion(Passage):
    other: EnsembleScore


def _render_error(samples, hz):
    """Residual power after rendering the best phase and level at one frequency."""
    phase = (2 * np.pi * hz / SR) * np.arange(len(samples))
    basis = np.column_stack((np.sin(phase), np.cos(phase)))
    coeff = np.linalg.lstsq(basis, samples, rcond=None)[0]
    residual = samples - basis @ coeff
    return float(residual @ residual / (samples @ samples))


def _pitch(pcm, a, z, note, track, tuning):
    # Require two distinct stable windows, with room to resolve a semitone.
    width = round(0.12 * SR)
    if z - a < width * 2 or note.pitch < 48 or note.pitch > 96:
        return None
    choices = [k for k in range(note.pitch - 1, note.pitch + 2) if track.low <= k <= track.high]
    if note.pitch not in choices or len(choices) < 2:
        return None
    winners = []
    for fraction in (0.25, 0.75):
        start = a + round((z - a) * fraction) - width // 2
        samples = pcm[start : start + width].astype(float)
        samples -= samples.mean()
        if samples @ samples < width * 16**2:
            return None
        errors = {k: _render_error(samples, tuning * 2 ** ((k - 69) / 12)) for k in choices}
        best = min(errors, key=errors.get)
        if errors[best] > 0.5 or errors[note.pitch] - errors[best] < 0.35:
            return None
        winners.append(best)
    return winners[0] if winners[0] == winners[1] else None


def _frame(bar, q):
    return round(SR * (bar.start + (bar.end - bar.start) * _performed(bar, q) / (PPQ * bar.quarters)))


def _release(pcm, bar, n, tuning, start, end):
    """Compare pitch-specific decay across nearby written release positions."""
    hz = tuning * 2 ** ((n.pitch - 69) / 12)
    if not 110 <= hz <= 2200 or end - start < 0.1 * SR:
        return None
    _, baseline = _edges(pcm, SR, start, end, hz, False, False)
    if baseline > 0.3:
        return None
    for shift in (-0.25, 0.25, -0.5, 0.5):
        duration = n.duration + shift
        if duration <= 0 or n.start + duration > bar.quarters:
            continue
        new_end = _frame(bar, n.start + duration)
        if new_end - start < 0.1 * SR or new_end + 0.1 * SR > len(pcm):
            continue
        _, contrast = _edges(pcm, SR, start, new_end, hz, False, False)
        # Silence and other pitches can also show an abrupt change.
        pre = pcm[new_end - round(0.08 * SR) : new_end].astype(float)
        if contrast > 0.8 and pre @ pre > len(pre) * 16**2 and _render_error(pre, hz) < 0.55:
            return duration
    return None


def proposals(req: Passage, folder: Path):
    """Yield once per symbol so the route can stop on disconnect."""
    rate, pcm = wavfile.read(folder / "audio.wav", mmap=True)
    if rate != SR or pcm.ndim != 1 or pcm.dtype != np.int16:
        raise ValueError("Choose a recording with a Scora mix.")
    tracks = {t.id: t for t in req.score.tracks}
    # Reserve all possible destinations of outbound ties, even if ambiguous.
    tied = set()
    for i in range(max(0, req.index - 1), req.index + req.count):
        b = req.score.bars[i]
        for n in b.notes:
            if n.tie:
                end = round((n.start + n.duration) * PPQ)
                pos = (i + 1, 0) if end == round(b.quarters * PPQ) else (i, end)
                tied.add((*pos, n.track, n.voice))
    for i, b in enumerate(req.bars, req.index):
        for n in b.notes:
            track = tracks[n.track]
            if (
                b.protected
                or n.locked
                or n.lyric
                or n.tie
                or n.technique
                or n.tuplet
                or n.string
                or n.cents
                or n.offset
                or _drums(track)
                or (i, round(n.start * PPQ), n.track, n.voice) in tied
            ):
                yield None
                continue
            a, z = _frame(b, n.start), _frame(b, n.start + n.duration)
            if z <= a or z > len(pcm):
                yield None
                continue
            # A nearby pitch or a second attack may explain the signal.
            overlap = [
                m
                for m in b.notes
                if m.id != n.id
                and m.start + m.duration > n.start
                and m.start + m.offset < n.start + n.duration + 0.5
            ]
            if any(abs(m.pitch - n.pitch) <= 2 for m in overlap):
                yield None
                continue
            pitch = _pitch(pcm, a, z, n, track, req.score.tuning)
            if pitch is not None:
                yield dict(
                    bar=i,
                    id=n.id,
                    pitch=pitch,
                    duration=n.duration,
                    reason="A neighboring pitch fits both rendered tone windows more closely.",
                )
                continue
            duration = _release(pcm, b, n, req.score.tuning, a, z)
            if duration is not None and not any(
                m.track == n.track and m.voice == n.voice and m.start + m.offset < n.start + duration
                for m in overlap
            ):
                yield dict(
                    bar=i,
                    id=n.id,
                    pitch=n.pitch,
                    duration=duration,
                    reason="The recorded pitch fades more sharply at this nearby release.",
                )
            else:
                yield None


class Detection(Record):
    track: Identifier
    pitch: Midi
    cents: float = Field(0, ge=-100, le=100)
    start: float = Field(ge=0)
    end: float = Field(gt=0)
    velocity: int = Field(80, ge=1, le=127)
    technique: Text = ""


def raw_draft(req: Passage, folder: Path):
    """Audition the original pre-notation hypotheses, preserving multiplicity."""
    path = folder / "detections.json"
    try:
        if not req.score.captured or path.stat().st_size > 32 * 1024**2:
            raise ValueError
        data = json.loads(path.read_bytes())
        initial = EnsembleScore.model_validate(data["original"])
        staff = {t.id for t in initial.tracks}
        if staff != {t.id for t in req.score.tracks} or req.score.tuning != initial.tuning:
            raise ValueError
        events = []
        for item in data["hits"]:
            if item["start"] >= req.bars[-1].end or item["end"] <= req.bars[0].start:
                continue
            hit = Detection.model_validate({k: item[k] for k in Detection.model_fields if k in item})
            if hit.track not in staff or hit.end <= hit.start:
                raise ValueError
            events.append(hit.model_dump())
            if len(events) > 256:
                raise ValueError
    except (KeyError, TypeError, ValueError, OSError):
        raise ValueError(
            "Use the original tuning and staves, up to 256 detections and a saved analysis under 32 MiB."
        ) from None
    return _compare(req, initial, events)


def compare(req: Opinion):
    """Compare audible intervals independently of bar numbers and note IDs."""
    a, z = req.bars[0].start, req.bars[-1].end
    other = req.other
    if other.bars[0].start > a or other.bars[-1].end < z:
        raise ValueError("The other draft must cover this interval in recording seconds.")
    if {t.id for t in req.score.tracks} != {t.id for t in other.tracks}:
        raise ValueError("Use the same staff IDs for this comparison.")
    if req.score.tuning != other.tuning:
        raise ValueError("Use the same concert tuning for both drafts.")

    return _compare(req, other, _events(other, a, z))


def _events(score, a, z, *, identities=False):
    if sum(len(b.notes) for b in score.bars) > 100_000:
        raise ValueError("Compare scores with at most 100,000 symbols.")
    notes = [e for e in plan(score, identities=identities)["events"] if e["start"] < z and e["end"] > a]
    if len(notes) > 256:
        raise ValueError("Select a passage with at most 256 sounding events.")
    return notes


def _compare(req, other, performance):
    def key(n):
        return n["track"], n["pitch"], n["cents"], round(n["start"], 6), round(n["end"], 6)

    heard = _events(req.score, req.bars[0].start, req.bars[-1].end, identities=True)
    current = Counter(map(key, heard))
    proposed = Counter(map(key, performance))
    remaining = current - proposed
    # A tie or a pedal can carry an earlier attack into this passage. Link
    # back to its source. When only some identical unisons match, their count
    # gives no basis for choosing which voice should change.
    ids = {n["id"] for n in heard if remaining[key(n)]}
    bars = {n.id: i for i, b in enumerate(req.score.bars) for n in b.notes if n.id in ids}
    rows, targets = [], []
    for n in heard:
        event = key(n)
        if remaining[event]:
            remaining[event] -= 1
            rows.append(event)
            targets.append(dict(bar=bars[n["id"]], id=None if proposed[event] else n["id"]))
    return dict(
        current=rows,
        targets=targets,
        other=list((proposed - current).elements()),
        render=dict(events=performance, tracks=other.tracks, tuning=other.tuning),
    )
