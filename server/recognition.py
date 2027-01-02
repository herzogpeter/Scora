"""Shared acoustic timeline for local ensemble decoders. No reference score input."""

import json
import math
from bisect import bisect_right
from dataclasses import asdict

import numpy as np

from . import audio, concert_clock
from .ensemble import EnsembleNote, EnsembleScore, Measure
from .profiles import orchestra_desks, tracks
from .pulse import warp

LINES = ["chamber", "satb", "renaissance", "romantic"]
BAND = ["pop", "rock", "jazz", "folk", "electronic"]
PROFILES = ["piano", "solo", *LINES, *BAND, "orchestra"]
SPLIT = BAND


def write_events(bars, hits, division):
    """Round each endpoint once, then split across measures with outgoing ties."""
    boundaries = [b.start for b in bars] + [bars[-1].end]
    units = [0]
    for b in bars:
        units.append(units[-1] + b.quarters)

    def position(sec):
        i = max(0, min(len(bars) - 1, bisect_right(boundaries, sec) - 1))
        u = bars[i].quarters * (sec - boundaries[i]) / (boundaries[i + 1] - boundaries[i])
        u = warp(bars[i], u, inverse=True)
        return units[i] + min(bars[i].quarters, max(0, math.floor(u * division + 0.5) / division))

    seen = set()
    for h in sorted(hits, key=lambda e: (e.start, -e.confidence)):
        if h.end <= boundaries[0] or h.start >= boundaries[-1] or h.end <= h.start:
            continue
        a = position(h.start)
        b = min(units[-1], max(position(h.end), a + 1 / division))
        key = h.track, h.voice, h.pitch, a
        if key in seen:
            continue
        seen.add(key)
        while a < b - 1e-7:
            j = bisect_right(units, a) - 1
            endpoint = min(units[j + 1], b)
            bars[j].notes.append(
                EnsembleNote(
                    track=h.track,
                    voice=h.voice,
                    pitch=h.pitch,
                    alternatives=h.alternatives,
                    start=a - units[j],
                    duration=endpoint - a,
                    tie=b > endpoint + 1e-7,
                    velocity=h.velocity,
                    confidence=round(float(np.clip(h.confidence, 0, 0.99)), 3),
                    technique=h.technique,
                    cents=h.cents,
                    tuplet=division if division & (division - 1) else 0,
                )
            )
            a = endpoint


def instrumentation(profile, selection=None):
    """Validate the roster before queuing work, and always preserve score order."""
    if profile not in PROFILES:
        raise ValueError("Unsupported recording profile.")
    roster = tracks(profile)
    if selection is None:
        return roster
    roster = orchestra_desks()
    if (
        profile != "orchestra"
        or not isinstance(selection, list)
        or not 1 <= len(selection) <= len(roster)
        or any(not isinstance(k, str) for k in selection)
        or len(set(selection)) != len(selection)
        or any(k.split("_")[0] not in selection for k in selection)
        or not set(selection) <= {t.id for t in roster}
    ):
        raise ValueError("Choose one or more different instruments from the orchestral roster.")
    return [t for t in roster if t.id in selection]


def recognize(y, profile, tuning, progress, stereo, split, folder, roster, instrument_model):
    from .keyboard import detect

    if profile in BAND:
        from . import band, stems

        separated = stems.isolate(y, stereo, progress) if split else None
        if folder and separated:
            for name, data in separated.items():
                audio.save_wav(folder / (name + ".wav"), data)
        return band.detect(y, tuning, profile, stereo, separated, progress)
    if profile == "orchestra":
        from .percussion import drums

        kit = drums(y) if any(t.family == "drums" for t in roster) else []
        roster = [t for t in roster if t.family != "drums"]
        if not roster:
            return kit
    frames = audio.predict(y, tuning, progress, 8, 75)
    progress(76, "Tracking attacks and assigning staves")
    if profile == "orchestra":
        from . import orchestral

        return kit + orchestral.detect(
            frames,
            y,
            tuning,
            roster,
            stereo,
            learned=instrument_model != "classic",
            phrases_always=instrument_model == "phrases",
        )
    if profile in LINES:
        from . import lines

        return lines.detect(frames, y, tuning, profile, stereo)
    return detect(frames, y, tuning, profile)


def separate_tracks(isolated, roster, tuning, length, progress, folder):
    """Decode one synchronized performance per staff, retaining doubles and divisi."""
    from dataclasses import replace

    from .keyboard import candidates

    hits = []
    step = 79 / len(roster)
    for i, track in enumerate(roster):
        signal = isolated(track.id)
        if signal.ndim != 1 or abs(len(signal) - length) > audio.SR * 0.08:
            raise ValueError(f"{track.name} must start with the mix and match its length within 80 ms.")
        if len(signal) < length:
            signal = np.pad(signal, (0, length - len(signal)))
        signal = signal[:length]
        if folder:
            audio.save_wav(folder / ("part-" + track.id + ".wav"), signal)
        # A selected instrument can rest through the entire test excerpt.
        if np.max(abs(signal)) < 1e-5:
            continue

        def update(percent, message, name=track.name):
            progress(percent, f"{name} · {message}")

        if track.family == "drums":
            from .percussion import drums

            hits.extend(drums(signal, isolated=True))
            continue
        frames = audio.predict(signal, tuning, update, 8 + i * step, 8 + (i + 1) * step)
        hits.extend(
            replace(hit, track=track.id)
            for hit in candidates(frames, signal, tuning)
            if track.low <= hit.pitch <= track.high
        )
        del frames, signal
    return hits


def decode(
    y,
    profile,
    bpm=120,
    meter="4/4",
    tuning=440,
    subdivision=4,
    *,
    key="C major",
    first=0,
    title="Recording",
    align=False,
    folder=None,
    stereo=None,
    split=False,
    parts=None,
    isolated=None,
    later=None,
    instrument_model="learned",
    section_mode="mix",
    progress=lambda *_: None,
):
    if profile not in PROFILES or not 1 <= subdivision <= 32 or (split and profile not in SPLIT):
        raise ValueError("Choose a supported transcription profile and grid.")
    if instrument_model not in ("classic", "learned", "phrases"):
        raise ValueError("Unknown instrument model.")
    if section_mode not in ("mix", "listen", "sections", "fused") or (
        section_mode != "mix" and (profile != "orchestra" or isolated is not None)
    ):
        raise ValueError("Choose section estimation for a single orchestral mix.")
    roster = instrumentation(profile, parts)
    tuning = tuning or concert_clock.estimate_tuning(y)
    template = Measure(meter=meter, bpm=bpm or 120, key=key)
    bars = concert_clock.fit(y, template, not bpm, first, align, later)
    if stereo is not None and np.array_equal(stereo[:, 0], stereo[:, 1]):
        stereo = None
    if isolated is not None:
        if profile != "orchestra":
            raise ValueError("Choose the orchestral profile for individual tracks.")
        hits = separate_tracks(isolated, roster, tuning, len(y), progress, folder)
    else:
        hits = recognize(y, profile, tuning, progress, stereo, split, folder, roster, instrument_model)
    if section_mode != "mix":
        from .section_pass import process

        hits = process(
            y, stereo, tuning, progress, roster, hits, section_mode, folder, instrument_model
        )
    progress(90, "Writing measures and ties")
    raw = hits
    shape = isolated is None and profile in ("orchestra", "piano")
    if shape:
        from .notation_time import refine

        hits = refine(raw, bars, roster, profile, y, tuning, subdivision)
    write_events(bars, hits, subdivision)
    if profile in BAND:
        from .ensemble_harmony import infer
        from .frets import positions

        positions(bars, roster)
        for b in bars:
            b.chords = infer(b, roster)
    score = EnsembleScore.model_validate(
        dict(
            title=title,
            profile=profile,
            audio=True,
            captured=folder is not None,
            tuning=tuning,
            tracks=roster,
            bars=[b.model_dump() for b in bars],
        )
    )
    if folder:
        # Only the raw detection sidecar is reusable. Never publish it via /media.
        payload = {"shape": shape, "hits": [asdict(h) for h in raw], "original": score.model_dump()}
        (folder / "detections.json").write_text(
            json.dumps(payload, default=lambda v: v.item(), allow_nan=False), encoding="utf-8"
        )
    return score
