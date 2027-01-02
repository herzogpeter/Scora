"""Transactional meter, quantization and harmony edits on a rehearsal copy."""

import math

from pydantic import Field

from .ensemble import EnsembleScore, Measure, Record, Symbol, Text


class Arrangement(Record):
    score: EnsembleScore
    first: int = Field(ge=1)
    last: int = Field(ge=1)
    meter: str | None = None
    key: str | None = None
    bpm: float | None = Field(None, ge=10, le=500)
    swing: float | None = Field(None, ge=0.5, le=0.75)
    section: Text | None = None
    chords: list[Symbol] | None = Field(None, max_length=128)
    infer: bool = False
    subdivision: int | None = Field(None, ge=1, le=32)
    strength: float = Field(1.0, ge=0, le=1)


def snap(bar, division, strength, protected):
    if not strength or bar.protected:
        return
    # Quantize the actual attack and release. Preserve the unsnapped fraction in offset.
    step = 1 / division

    def nearest(t):
        return min(bar.quarters, max(0, math.floor(t * division + 0.5) * step))

    for n in bar.notes:
        if n.locked or n.tie or n.id in protected:
            continue
        old = n.start + n.offset
        at = nearest(old)
        if at >= bar.quarters - 1e-8:
            at = (math.ceil(bar.quarters * division) - 1) / division
        release = min(bar.quarters, max(at + step, nearest(n.start + n.duration)))
        end = n.start + n.duration
        target = old + (at - old) * strength
        end = end + (release - end) * strength
        n.start = at if strength == 1 else target
        n.duration = end - n.start
        n.offset = 0
        n.tuplet = division if strength == 1 and division & (division - 1) else 0


def arrange(request: Arrangement):
    p = request.score.model_copy(deep=True)
    a, z = request.first - 1, request.last
    if not a < z <= len(p.bars):
        raise ValueError("Select a consecutive range inside the score.")
    if request.chords is not None and request.infer:
        raise ValueError("Choose either manual chords or a fresh estimate.")
    changes = request.model_dump(include={"meter", "key", "bpm", "swing"}, exclude_none=True)
    links = set()
    clock = p.bars[0].start
    for i, bar in enumerate(p.bars):
        protected = set()
        for n in sorted(bar.notes, key=lambda item: item.start):
            key = (n.track, n.pitch, n.voice, n.cents)
            if (*key, round(n.start, 6)) in links:
                protected.add(n.id)
            if n.tie:
                links.add((*key, round(n.start + n.duration, 6)))
        links = {(*k[:-1], 0) for k in links if abs(k[-1] - bar.quarters) < 1e-6}
        if a <= i < z:
            if request.section is not None and i == a:
                bar.section = request.section
            if request.chords is not None and i == a:
                bar.chords = sorted(request.chords, key=lambda c: c.start)
            if "meter" in changes and changes["meter"] != bar.meter:
                if links:
                    raise ValueError(f"Resolve outgoing ties in bar {i + 1} before changing its meter.")
                bar.pulses = []
            bar = Measure.model_validate({**bar.model_dump(), **changes})
            if request.subdivision:
                snap(bar, request.subdivision, request.strength, protected)
            if request.infer and not bar.protected:
                from .ensemble_harmony import infer

                bar.chords = infer(bar, p.tracks)
            p.bars[i] = bar
        if not p.audio and i >= a and ("bpm" in changes or "meter" in changes):
            bar.start = clock
            bar.end = clock + 60 * bar.quarters / bar.bpm
        clock = bar.end
    return EnsembleScore.model_validate(p.model_dump())
