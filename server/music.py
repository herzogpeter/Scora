"""Shared written-pitch model. Durations and figure offsets are sixteenth notes."""

from __future__ import annotations

import re
from itertools import accumulate
from typing import Annotated, Literal

from pydantic import BaseModel, Field, model_validator

LETTERS = "CDEFGAB"
NATURAL = (0, 2, 4, 5, 7, 9, 11)
ACC = {"b": -1, "": 0, "#": 1, "n": 0}
MAJOR = "Cb Gb Db Ab Eb Bb F C G D A E B F# C#".split()
MINOR = "Ab Eb Bb F C G D A E B F# C# G# D# A#".split()
PARTS = ["Soprano", "Violin I", "Violin II", "Basso continuo"]
DURATIONS = {
    1: "16th",
    2: "eighth",
    3: "eighth",
    4: "quarter",
    6: "quarter",
    8: "half",
    12: "half",
    16: "whole",
}


def fifths(key):
    tonic, mode = key.split()
    return {"minor": MINOR, "major": MAJOR}[mode].index(tonic) - 7


def signature(key):
    n = fifths(key)
    return {letter: ("#" if n > 0 else "b") for letter in ("FCGDAEB" if n > 0 else "BEADGCF")[: abs(n)]}


def midi(p):
    if p == "R":
        return None
    return (int(p[-1]) + 1) * 12 + NATURAL[LETTERS.index(p[0])] + ACC[p[1:-1]]


def degree(p):
    return int(p[-1]) * 7 + LETTERS.index(p[0])


def spell(m, key):
    sig = signature(key)

    def cost(note):
        letter, a = note[0], note[1:-1]
        if a == sig.get(letter, ""):
            return 0
        if "minor" in key and (midi(key.split()[0] + "4") - m) % 12 == 1:
            if letter == LETTERS[LETTERS.index(key[0]) - 1]:
                return 0
        return (1 if not a else 2) + (a == ("b" if fifths(key) >= 0 else "#"))

    names = [
        letter + a + str((m - n - ACC[a]) // 12 - 1)
        for letter, n in zip(LETTERS, NATURAL)
        for a in ("", "b", "#")
        if (m - n - ACC[a]) % 12 == 0
    ]
    return min(names, key=cost)


def offsets(notes):
    return zip(accumulate([n.d for n in notes], initial=0), notes)


def intervals(bass, upper, key):
    """Keep diatonic spelling separate from semitone distance and compare to key."""
    sig = signature(key)
    if bass == "R":
        return {}
    found = {}
    for p in upper:
        if p == "R" or midi(p) <= midi(bass):
            continue
        number = (degree(p) - degree(bass)) % 7 + 1
        a = p[1:-1]
        found.setdefault(8 if number == 1 else number, set()).add(
            "" if a == sig.get(p[0], "") else a or "n"
        )
    return found


def infer_figure(bass, upper, key):
    """Describe sounding intervals, never invent a missing sixth or alteration."""
    actual = intervals(bass, upper, key)
    numbers = set(actual)
    if actual.get(8) == {""}:
        numbers.remove(8)
    if not numbers:
        return ""
    omit = set()
    if 3 in numbers and numbers & {6, 7} and actual[3] == {""}:
        omit.add(3)
    if {5, 7} <= numbers and actual[5] == {""}:
        omit.add(5)
    if {3, 4, 6} <= numbers and actual[6] == {""}:
        omit.add(6)
        omit.discard(3)
    # A compound 2 is usually written 9 outside the 4/2 sonority.
    if (
        2 in numbers
        and not numbers & {4, 6}
        and all(
            degree(p) - degree(bass) >= 8
            for p in upper
            if p != "R" and (degree(p) - degree(bass)) % 7 == 1
        )
    ):
        numbers.remove(2)
        numbers.add(9)
        actual[9] = actual[2]
    return "/".join(a + str(n) for n in sorted(numbers - omit, reverse=True) for a in sorted(actual[n]))


def parse_figure(value):
    return [
        (int(s[-1]) if s[-1].isdigit() else 3, s[0] if s[0] in "bn#" else "")
        for s in value.split("/")
        if s
    ]


def realize(bass, figure, key):
    """Conservative keyboard voicing of abbreviated thoroughbass above the bass."""
    if bass == "R" or not figure:
        return []
    written = dict(parse_figure(figure))
    numbers = set(written)
    if 2 in numbers:
        numbers |= {4, 6}
    elif {3, 4} <= numbers:
        numbers.add(6)
    elif 6 in numbers:
        if 4 not in numbers:
            numbers.add(3)
    elif 4 in numbers:
        numbers.add(5)
    else:
        numbers |= {3, 5}
    sig = signature(key)
    notes = []
    for n in sorted(numbers):
        d = degree(bass) + n - 1
        letter = LETTERS[d % 7]
        a = written.get(n) or sig.get(letter, "")
        p = midi(letter + ("" if a == "n" else a) + str(d // 7))
        while p < 53:
            p += 12
        if p <= 88:
            notes.append(p)
    return notes


PITCH_PATTERN = r"^(R|[A-G][b#]?[1-7])$"
FIGURE_PATTERN = r"^(?:[bn#]?[2-9]|[bn#])(?:/[bn#]?[2-9]){0,6}$"


class Note(BaseModel):
    ai_edited: bool = False
    tie: bool = False
    triplet: int = Field(default=0, ge=0, le=3)
    lyric: str = Field(default="", max_length=80, pattern=r"^[^\x00-\x1f]*$")
    shift: float = Field(default=0, ge=-0.49, le=0.49)
    ornament: Literal["trill", "turn", "mordent", "appoggiatura"] | None = None
    grace: str | None = Field(default=None, pattern=r"^[A-G][b#]?[1-7]$")
    confidence: float | None = Field(default=None, ge=0, le=1)
    locked: bool = False
    p: str = Field(pattern=PITCH_PATTERN)
    d: int = Field(ge=1, le=16)


class Bar(BaseModel):
    ai_figures: bool = False
    source_measure: int | None = Field(default=None, ge=1)
    pickup: int = Field(default=0, ge=0, lt=16)
    keyboard: dict[
        int, Annotated[list[Annotated[str, Field(pattern=r"^[A-G][b#]?[1-7]$")]], Field(max_length=6)]
    ] = Field(default_factory=dict, max_length=16)
    pulse: list[float] = Field(default_factory=list, max_length=5)
    figures_edited: bool = False
    parts: list[list[Note]] = Field(min_length=4, max_length=4)
    figures: dict[int, str] = Field(default_factory=dict)
    slurs: list[tuple[int, int, int]] = Field(default_factory=list)


class Layout(BaseModel):
    paper: Literal["a4", "letter", "a3"] = "a4"
    staff_size: int = Field(default=17, ge=12, le=24)
    system_bars: int = Field(default=0, ge=0, le=12)
    breaks: list[Annotated[int, Field(ge=1, le=4000)]] = Field(default_factory=list, max_length=4000)


class Project(BaseModel):
    edition: str = Field(default="", max_length=120)
    layout: Layout = Field(default_factory=Layout)
    accepted: list[Annotated[str, Field(max_length=120)]] = Field(
        default_factory=list, max_length=50000
    )
    ignored: list[Annotated[str, Field(max_length=64)]] = Field(default_factory=list, max_length=150)
    continuo_style: Literal["simple", "full", "sparse", "french", "italian"] = "simple"
    print_keyboard: bool = False
    ornament_style: Literal["measured", "florid", "restrained", "custom"] = "measured"
    ornament_rate: int = Field(default=9, ge=4, le=18)
    ornament_lean: int = Field(default=50, ge=10, le=75)
    id: str = Field(pattern=r"^(study|[a-f0-9]{32})$")
    title: str = Field(min_length=1, max_length=120)
    key: str
    bpm: float = Field(ge=25, le=240)
    meter: str = Field(pattern=r"^(2/4|3/4|4/4|6/8)$")
    tuning: float = Field(ge=390, le=466)
    bars: list[Bar] = Field(min_length=1, max_length=4000)
    starts: list[Annotated[float, Field(ge=0, le=8000)]]
    duration: float = Field(gt=0, le=7200)
    video: str = Field(default="", pattern=r"^([a-zA-Z0-9_-]{11})?$")
    offset: float = Field(default=0, ge=-7200, le=86400)
    stems: bool = False
    strings: bool = False
    model: str = "Study"

    @property
    def ticks(self):
        return int(self.meter[0]) * 16 // int(self.meter[-1])

    @model_validator(mode="after")
    def check_score(self):
        if not re.fullmatch("[A-G][b#]? (major|minor)", self.key):
            raise ValueError("Invalid key")
        fifths(self.key)
        if any(n >= len(self.bars) for n in self.layout.breaks):
            raise ValueError("Choose system breaks before the last bar.")
        if len(self.starts) != len(self.bars) + 1 or any(
            y - x < 0.1 for x, y in zip(self.starts, self.starts[1:])
        ):
            raise ValueError("Bar boundaries must increase")
        for i, b in enumerate(self.bars):
            if b.pickup >= self.ticks:
                raise ValueError("Pickup padding must be shorter than a measure")
            if any(
                t < 0 or t >= self.ticks or len(set(map(midi, chord))) != len(chord)
                for t, chord in b.keyboard.items()
            ):
                raise ValueError("Use distinct keyboard pitches at a beat inside the bar.")
            if b.pulse and (
                len(b.pulse) != int(self.meter[0]) - 1
                or not all(a + 0.02 < c for a, c in zip([0, *b.pulse], [*b.pulse, 1]))
            ):
                raise ValueError("Invalid beat timing")
            if any(part and part[0].shift for part in b.parts):
                raise ValueError("Move the bar boundary to adjust the first note.")
            if any(
                (n.ornament and n.p == "R") or (n.grace and n.ornament != "appoggiatura")
                for part in b.parts
                for n in part
            ):
                raise ValueError("Ornaments need a pitched note. Grace pitches apply to appoggiaturas.")
            if any(n.d not in DURATIONS for part in b.parts for n in part):
                raise ValueError("Use a standard or dotted duration")
            for part in b.parts:
                for k, note in enumerate(part):
                    if not note.triplet:
                        continue
                    first = k - note.triplet + 1
                    if first < 0 or part[first].triplet != 1:
                        raise ValueError("A triplet must start with its first note.")
                    if note.triplet == 1:
                        group = part[k : k + 3]
                        if [(n.triplet, n.d) for n in group] != [(1, 1), (2, 2), (3, 1)]:
                            raise ValueError("Use complete eighth-note triplets in a single bar.")
                        if not any(n.shift for n in group):
                            group[1].shift, group[2].shift = 1 / 3, -1 / 3
            if any(sum(n.d for n in notes) != self.ticks for notes in b.parts):
                raise ValueError(f"Bar {i + 1} does not fill the meter")
            for t, f in b.figures.items():
                if not (0 <= t < self.ticks) or not re.fullmatch(FIGURE_PATTERN, f):
                    raise ValueError(f"Invalid figure at bar {i + 1}. Use 6, 6/4, #3, n or b7.")
        return self


def grid(bar):
    return [[n.p for n in part for _ in range(n.d)] for part in bar.parts]


def suggested(bar, key):
    g = grid(bar)
    result = {}
    for t, n in offsets(bar.parts[3]):
        f = infer_figure(n.p, [p[t] for p in g[:3]], key)
        if f:
            result[t] = f
        if n.p == "R":
            continue
        # Preserve clear 4→3, 7→6 and 9→8 changes over a stationary bass.
        for part in g[:3]:
            start = part[t]
            if start == "R" or midi(start) <= midi(n.p):
                continue
            interval = (degree(start) - degree(n.p)) % 7 + 1
            if interval not in (2, 4, 7):
                continue
            u = next((j for j in range(t + 1, t + n.d) if part[j] != start), None)
            if (
                u is None
                or part[u] == "R"
                or degree(start) - degree(part[u]) != 1
                or midi(start) - midi(part[u]) not in (1, 2)
            ):
                continue
            if interval == 2 and degree(start) - degree(n.p) < 8:
                continue
            target = infer_figure(n.p, [v[u] for v in g[:3]], key)
            if interval == 2:
                target = "8/" + target if target else "8"
            if target and target != f:
                result[u] = target
    return result


def harmony(bar, key):
    boundaries = sorted(
        set(bar.figures) | {t for t, n in offsets(bar.parts[3])} | {sum(n.d for n in bar.parts[3])}
    )
    bass = grid(bar)[3]
    return [
        (t, u - t, realize(bass[t], bar.figures[t], key))
        for t, u in zip(boundaries, boundaries[1:])
        if t in bar.figures
    ]


def contextual_suggestions(bars: list[Bar], key: str, index: int) -> dict[int, str]:
    """Contextual reduction, preserving the single-bar suggested() API."""
    from .figure_context import contextual_suggestions as infer

    return infer(bars, key, index)
