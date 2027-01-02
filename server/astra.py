"""Audio-first Ensemble transcription. No account or transport is opened on import."""

from collections import Counter, defaultdict, deque
from math import ceil
from typing import Literal

import numpy as np
from pydantic import Field, StrictBool, model_validator

from . import audio, recognition
from .audition import plan
from .ensemble import EnsembleNote, EnsembleScore, Measure, Record, Text, Track
from .ensemble_export import PPQ

# Minutes per reader and maximum number of self-reviews, before reconciliation.
LIMITS = {"quick": (10, 1), "studio": (40, 3), "meticulous": (60, 4)}
WINDOW = 24
MAX_SECONDS = 300
Mode = Literal["quick", "studio", "meticulous"]
Use = Literal["auto", "hint", "lock"]


class Guide(Record):
    use: Literal["hint", "lock"]
    value: Text


class Options(Record):
    mode: Mode
    minutes: int = Field(ge=1, le=480)
    listeners: int = Field(ge=1, le=3)
    roster: Use = "lock"
    guidance: dict[Literal["meter", "bpm", "key", "tuning", "first", "style", "form"], Guide] = {}
    reference: Use = "auto"
    focus: Literal["full", "rhythm", "instruments", "missed notes", "releases"] = "full"
    timbre: bool = False

    @model_validator(mode="after")
    def valid(self):
        if self.listeners not in {"quick": (1,), "studio": (1, 2), "meticulous": (2, 3)}[self.mode]:
            raise ValueError("Choose a supported listener count.")
        for name, g in self.guidance.items():
            if not g.value.strip():
                raise ValueError("Enter guidance or choose Auto.")
            if name in ("style", "form") and g.use == "lock":
                raise ValueError("Style and form are listening hints only.")
            if name in ("meter", "key"):
                Measure(**{name: g.value})
            elif name in ("bpm", "first", "tuning"):
                low, high = {"bpm": (25, 240), "first": (0, WINDOW), "tuning": (300, 550)}[name]
                if not low <= float(g.value) <= high:
                    raise ValueError(f"Check {name} guidance.")
        return self


class Selection(Record):
    options: Options
    profile: str
    parts: list[str] | None = None
    title: Text = "Recording"
    start: float = Field(0, ge=0, lt=1800)
    end: float | None = Field(None, gt=0, le=1800)
    supplied: EnsembleScore | None = None

    @model_validator(mode="after")
    def valid(self):
        recognition.instrumentation(self.profile, self.parts)
        if self.end is not None and self.end <= self.start:
            raise ValueError("Select a positive recording interval.")
        if (self.supplied is None) != (self.options.reference == "auto"):
            raise ValueError("Choose a Score JSON for Hint or Lock, or remove the supplied score.")
        return self


class Tone(Record):
    staff: int = Field(ge=0, lt=64)
    voice: int = Field(ge=1, le=128)
    pitch: int = Field(ge=0, le=127)
    cents: float = Field(ge=-100, le=100)
    velocity: int = Field(ge=1, le=127)
    start: float = Field(ge=0, lt=WINDOW)
    end: float = Field(gt=0, le=WINDOW)
    carry: StrictBool
    continues: StrictBool
    uncertain: StrictBool


class Draft(Record):
    heard: StrictBool
    abstain: StrictBool
    summary: Text
    meter: Text
    bpm: float = Field(ge=25, le=240)
    key: Text
    tuning: float = Field(ge=300, le=550)
    first: float = Field(ge=0, lt=WINDOW)
    notes: list[Tone] = Field(max_length=512)

    def check(self, options, tracks, seconds, index, count):
        if not self.heard or self.abstain:
            raise ValueError(
                "The listener abstained or could not hear the clip. The last draft is safe."
            )
        Measure(meter=self.meter, key=self.key)
        if self.first >= seconds:
            raise ValueError("The proposed downbeat falls outside this passage.")
        for name, g in options.guidance.items():
            if g.use == "lock" and (name != "first" or not index):
                expected = g.value if name in ("meter", "key") else float(g.value)
                if getattr(self, name) != expected:
                    raise ValueError(f"Listener changed locked {name}. Keep the existing draft.")
        for n in self.notes:
            if n.staff >= len(tracks) or not tracks[n.staff].low <= n.pitch <= tracks[n.staff].high:
                raise ValueError("The proposed staff or pitch is outside the chosen instruments.")
            if n.end > seconds + 1e-7 or n.end - n.start < 0.002:
                raise ValueError("A note falls outside the selected passage.")
            if (n.carry and (not index or n.start != 0)) or (
                n.continues and (index == count - 1 or abs(n.end - seconds) > 1e-7)
            ):
                raise ValueError("A continuation must meet a passage boundary.")
        return self

    def signature(self):
        return self.model_dump(exclude={"summary", "notes"}), sorted(
            tuple(n.model_dump().values()) for n in self.notes
        )


def windows(seconds):
    if not 0.25 <= seconds <= MAX_SECONDS:
        raise ValueError("Select 0.25–300 seconds for Astra or use Local for longer recordings.")
    frames = round(seconds * audio.SR)
    count = ceil(frames / (WINDOW * audio.SR))
    edges = [round(frames * i / count) / audio.SR for i in range(count + 1)]
    return list(zip(edges, edges[1:]))


def budgets(options, count):
    cap = LIMITS[options.mode][0]
    total = count * options.listeners * cap
    return dict(per_reader=cap, maximum=total, budget=min(total, options.minutes))


def render(draft, tracks, seconds, target):
    """Render exactly this listener's submitted event intervals, with short de-click ramps."""
    mix = np.zeros(round(audio.SR * seconds), dtype=np.float64)
    for n in draft.notes:
        a, b = round(n.start * audio.SR), round(n.end * audio.SR)
        hz = draft.tuning * 2 ** ((n.pitch - 69 + n.cents / 100) / 12)
        t = np.arange(b - a) / audio.SR
        phase = 2 * np.pi * hz * t
        wave = np.sin(phase)
        staff = tracks[n.staff]
        if staff.family == "drums":
            wave *= np.exp(-t * 32)
        elif 2 * hz < 0.45 * audio.SR:
            wave += (0.35 if staff.family in ("strings", "brass") else 0.12) * np.sin(2 * phase)
        ramp = np.minimum(1, np.minimum(t, t[::-1]) / 0.004)
        mix[a:b] += wave * ramp * n.velocity / 127
    audio.save_wav(target, mix * (0.8 / max(1.0, np.max(abs(mix)))))


def checks(draft, tracks, pcm, options):
    """Only called after the independent readings have been committed."""
    from .phrase_evidence import _edges

    issues = []
    events = sorted(enumerate(draft.notes), key=lambda pair: pair[1].start)
    ends = {}
    for i, n in events:
        reasons = []
        if n.uncertain:
            reasons.append("uncertain")
        if ends.get(n.pitch, -1) > n.start:
            reasons.append("overlap or unison")
        ends[n.pitch] = max(ends.get(n.pitch, 0), n.end)
        a, z = round(n.start * audio.SR), round(n.end * audio.SR)
        if z - a >= 128 and tracks[n.staff].family != "drums":
            hz = draft.tuning * 2 ** ((n.pitch - 69 + n.cents / 100) / 12)
            onset, release = _edges(pcm, audio.SR, a, z, hz, n.carry, n.continues)
            if not n.carry and onset < 0.2:
                reasons.append("check attack")
            if not n.continues and release < 0.2:
                reasons.append("check release")
        if reasons:
            issues.append(dict(note=i, at=n.start, flags=reasons))
    if options.timbre:
        from . import instruments
        from .performance import Hit
        from .profiles import INSTRUMENTS

        programs = {INSTRUMENTS[k].program for k in instruments.CLASSES}
        eligible = [
            (i, Hit(n.start, n.end, n.pitch, tracks[n.staff].id, 1, cents=n.cents))
            for i, n in events
            if tracks[n.staff].program in programs and n.end - n.start >= 0.1
        ]
        if eligible:
            try:
                votes = instruments.activity([h for _, h in eligible], pcm, draft.tuning)
                for i, hit in eligible:
                    staff = tracks[draft.notes[i].staff]
                    vote = votes[id(hit)]
                    if instruments.support(vote, staff) < max(vote.values()) / 2:
                        issues.append(dict(note=i, at=hit.start, flags=["check instrument"]))
            except (OSError, ValueError, KeyError, EOFError):
                issues.append(dict(flags=["local instrument evidence unavailable"]))
    if not options.timbre:
        for i, n in events:
            # Even without a classifier, check competing staves and extreme registers.
            t = tracks[n.staff]
            if t.family != "drums" and min(t.high - n.pitch, n.pitch - t.low) < 2:
                issues.append(dict(note=i, at=n.start, flags=["check staff range"]))
    return issues


def clipped(draft):
    return draft.model_copy(
        update={
            "notes": [n.model_copy(update={"carry": False, "continues": False}) for n in draft.notes]
        }
    )


def clock_checks(score, draft):
    """Try actual reversible alternatives. Do not select one by agreement."""
    from .reading import Reading, rewrite

    comments = []
    if draft.first and any(n.start < draft.first for n in draft.notes):
        comments.append("check pickup before downbeat")
    for rate in ("half", "double"):
        try:
            rewrite(Reading(score=score, rate=rate, meter=draft.meter))
        except (ValueError, ArithmeticError):
            comments.append(rate + " pulse cannot be rewritten exactly")
    return comments


def disagreement(left, right):
    def counts(d):
        return Counter(
            (n.staff, n.voice, n.pitch, n.cents, n.start, n.end, n.carry, n.continues) for n in d.notes
        )

    a, b = counts(left), counts(right)
    examples = []
    for side, delta in [("first", a - b), ("other", b - a)]:
        for row, multiplicity in list(delta.items())[:12]:
            staff, voice, pitch, cents, start, end, carry, continues = row
            examples.append(
                dict(
                    side=side,
                    staff=staff,
                    voice=voice,
                    pitch=pitch,
                    cents=cents,
                    start=start,
                    end=end,
                    copies=multiplicity,
                    carry=carry,
                    continues=continues,
                )
            )
    return dict(
        only_first=sum((a - b).values()),
        only_other=sum((b - a).values()),
        examples=examples,
        clocks=[
            key
            for key in ("first", "bpm", "meter", "tuning", "key")
            if getattr(left, key) != getattr(right, key)
        ],
    )


def joined(parts):
    """Match explicit continuations one-to-one. Never infer ties from pitch proximity."""
    opened = defaultdict(deque)
    hits = []
    for start, end, draft in parts:
        following = defaultdict(deque)
        for n in sorted(draft.notes, key=lambda item: (item.start, not item.carry)):
            key = (n.staff, n.voice, n.pitch, n.cents)
            if n.carry:
                if not opened.get(key):
                    raise ValueError(
                        "Unmatched continuation at the passage join. Inspect the separate drafts."
                    )
                hit = opened[key].popleft()
                hit.end = min(end, start + n.end)
            else:
                hit = n.model_copy(update=dict(start=start + n.start, end=min(end, start + n.end)))
                hits.append(hit)
            if n.continues:
                following[key].append(hit)
        if any(opened.values()):
            raise ValueError("A release is unclear at a passage join. Inspect the separate drafts.")
        opened = following
    if any(opened.values()):
        raise ValueError("This draft ends in an unresolved continuation. Inspect a single passage.")
    return hits


def notation(parts, tracks: list[Track], profile, title):
    """One steady written grid across all cuts. Verify every sounding event after splitting."""
    first = parts[0][2]
    origin, finish = parts[0][0], parts[-1][1]
    measure = Measure(meter=first.meter, key=first.key, bpm=first.bpm)
    step = 60 / first.bpm
    duration = measure.quarters * step
    if any(d.tuning != first.tuning for _, _, d in parts):
        raise ValueError("Tuning differs across passages. Inspect the readings individually.")
    bars = []
    from .reading import _meter

    def short_meter(seconds):
        return _meter(max(1, round(8 * seconds / step)) / 8, measure)

    if first.first:
        bars.append(
            Measure(
                start=origin,
                end=origin + first.first,
                meter=short_meter(first.first),
                key=first.key,
                bpm=first.bpm,
            )
        )
    for a, _, d in parts[1:]:
        if (d.bpm, d.key, d.meter) != (first.bpm, first.key, first.meter):
            raise ValueError(
                "The written clocks or keys disagree. Compare individual passages or use Local."
            )
        beats = (a + d.first - origin - first.first) / duration
        if abs(beats - round(beats)) * duration > 0.04:
            raise ValueError("Downbeats disagree at a join. Inspect the separate readings.")
    edge = origin + first.first
    while edge < finish - 1e-9:
        z = min(finish, edge + duration)
        meter = first.meter if abs(z - edge - duration) < 1e-7 else short_meter(z - edge)
        bars.append(Measure(start=edge, end=z, meter=meter, key=first.key, bpm=first.bpm))
        edge = z
        if len(bars) > 4000:
            raise ValueError("Too many bars. Select a shorter passage.")
    from bisect import bisect_right

    boundaries = [b.start for b in bars] + [finish]
    expected = {}
    for n in sorted(joined(parts), key=lambda event: event.start):
        index = bisect_right(boundaries, n.start) - 1
        while index < len(bars):
            bar = bars[index]
            units = bar.quarters / (bar.end - bar.start)
            a = max(0, round((n.start - bar.start) * units * PPQ))
            z = min(round(bar.quarters * PPQ), round((n.end - bar.start) * units * PPQ))
            more = n.end > bar.end + 1e-9
            if z <= a:
                raise ValueError("A boundary is too close to an attack or release for this grid.")
            note = EnsembleNote(
                track=tracks[n.staff].id,
                pitch=n.pitch,
                cents=n.cents,
                voice=n.voice,
                velocity=n.velocity,
                start=a / PPQ,
                duration=(z - a) / PPQ,
                tie=more,
            )
            bar.notes.append(note)
            if n.start >= bar.start - 1e-10:
                expected[note.id] = n
            if not more:
                break
            index += 1
    score = EnsembleScore(
        title=title,
        profile=profile,
        tracks=tracks,
        tuning=first.tuning,
        bars=[Measure.model_validate(b.model_dump()) for b in bars],
        audio=True,
    )
    actual = plan(score, identities=True, sustain=False)["events"]
    if len(actual) != len(expected):
        raise ValueError("A repeated attack became ambiguous. Inspect individual drafts.")
    for e in actual:
        n = expected.get(e["id"])
        if not n or max(abs(e["start"] - n.start), abs(e["end"] - n.end)) > 0.00025:
            raise ValueError("A tied release cannot fit this clock. Inspect individual drafts.")
    return score
