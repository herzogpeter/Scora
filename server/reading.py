"""Re-bar the edited notation without detecting, quantizing or ranking notes."""

from bisect import bisect_right
from itertools import accumulate
from typing import Literal

from pydantic import Field

from .audition import plan
from .ensemble import EnsembleScore, Measure, Record, uid
from .ensemble_export import PPQ, _collect
from .pulse import warp


class Reading(Record):
    score: EnsembleScore
    rate: Literal["half", "same", "double"]
    meter: str
    pickup: float = Field(0, ge=0, lt=128, multiple_of=0.125)


def _meter(length, target):
    """Use an explicit short meter for an opening or closing partial measure."""
    if length == target.quarters:
        return target.meter
    denominator = int(target.meter.split("/")[1])
    for d in dict.fromkeys([denominator, 2, 4, 8, 16, 32, 1]):
        count = length * d / 4
        if count.is_integer() and 1 <= count <= 32:
            return f"{int(count)}/{d}"
    raise ValueError("The partial measure cannot be written exactly. Try another meter or pickup.")


def _bounds(total, pickup, length):
    if pickup >= min(length, total):
        raise ValueError("Keep the pickup shorter than the new bar and the score.")
    result = [0.0]
    if pickup:
        result.append(pickup)
    while result[-1] < total:
        if len(result) > 4000:
            raise ValueError("This reading exceeds 4,000 bars. Try a longer meter.")
        result.append(min(total, result[-1] + length))
    return result


def _grid(score, scale, target, old, edges):
    def seconds(q):
        if q == old[-1]:
            return score.bars[-1].end
        i = bisect_right(old, q) - 1
        b = score.bars[i]
        return b.start + (b.end - b.start) * warp(b, (q - old[i]) / scale) / b.quarters

    result = []
    for a, z in zip(edges, edges[1:]):
        b = score.bars[bisect_right(old, a) - 1]
        if not 10 <= b.bpm * scale <= 500:
            raise ValueError("This would move the written tempo outside 10–500 BPM.")
        meter = _meter(z - a, target)
        beats = int(meter.split("/")[0])
        start, end = seconds(a), seconds(z)
        if end <= start:
            raise ValueError("The new pulse times are too close together.")
        pulses = [(seconds(a + (z - a) * k / beats) - start) / (end - start) for k in range(1, beats)]
        if all(abs(f - k / beats) < 1e-12 for k, f in enumerate(pulses, 1)):
            pulses = []
        result.append(
            Measure(
                meter=meter,
                start=start,
                end=end,
                pulses=pulses,
                key=b.key,
                bpm=b.bpm * scale,
            )
        )
    return result


def _verify(source, candidate):
    # Check each attack by stable ID, even among identical unisons. Check key-up
    # separately so that a pedal cannot hide a moved release.
    for sustain in (False, True):

        def events(score):
            return {e["id"]: e for e in plan(score, identities=True, sustain=sustain)["events"]}

        before, after = events(source), events(candidate)
        if before.keys() != after.keys():
            raise ValueError("The new boundaries would change which notes are tied or reattacked.")
        for key, original in before.items():
            changed = after[key]
            if any(abs(original[k] - changed[k]) > 1e-8 for k in ("start", "end")):
                raise ValueError(
                    "The recorded timing cannot fit this pulse map exactly. "
                    "Try another meter or keep the current reading."
                )
            if any(original[k] != changed[k] for k in original if k not in ("start", "end")):
                raise ValueError("This reading would change a sounding note.")
        if not any(t.family == "piano" for t in source.tracks):
            break
    return len(before)


def rewrite(request: Reading):
    source = request.score
    if any(b.protected for b in source.bars):
        raise ValueError("Remove bar protection before rewriting the whole score.")
    scale = {"half": 0.5, "same": 1.0, "double": 2.0}[request.rate]
    try:
        target = Measure(meter=request.meter)
    except ValueError:
        raise ValueError("Use a meter such as 3/4 or 6/8, with 1–32 beats.") from None
    if any(b.swing != 0.5 for b in source.bars):
        raise ValueError("This reading needs straight timing. Keep the existing swing for playback.")
    if sum(len(b.notes) for b in source.bars) > 100_000:
        raise ValueError("Compare readings on scores of at most 100,000 symbols.")
    old = list(accumulate((b.quarters * scale for b in source.bars), initial=0.0))
    edges = _bounds(old[-1], request.pickup, target.quarters)
    bars = _grid(source, scale, target, old, edges)
    _, _, outgoing, *_ = _collect(source)
    splits = 0
    for i, bar in enumerate(source.bars):
        j = bisect_right(edges, old[i]) - 1
        if edges[j] != old[i] and (
            bar.section or bar.key != source.bars[i - 1].key or bar.bpm != source.bars[i - 1].bpm
        ):
            raise ValueError(f"A section, key or tempo change at bar {i + 1} needs a bar line.")
        if bar.section:
            bars[j].section = bar.section
        for chord in bar.chords:
            position = old[i] + chord.start * scale
            k = bisect_right(edges, position) - 1
            if k >= len(bars):
                raise ValueError("A chord falls beyond the new score.")
            bars[k].chords.append(chord.model_copy(update={"start": position - edges[k]}))
        # Stable order matters for simultaneous ties in a single voice.
        for note in sorted(bar.notes, key=lambda n: n.start):
            if note.tie and note.id not in outgoing:
                raise ValueError(f"Resolve the unmatched tie in bar {i + 1} before changing the pulse.")
            a = old[i] + note.start * scale
            z = old[i] + (note.start + note.duration) * scale
            if z > old[i + 1] + 1e-10 or z <= a:
                raise ValueError(f"Check the end of a note in bar {i + 1}.")
            z = min(z, old[i + 1])
            k = bisect_right(edges, a) - 1
            pos = a
            while pos < z:
                end = min(z, edges[k + 1])
                start = pos - edges[k]
                offset = note.offset * scale if pos == a else 0
                if start + offset < 0 or offset >= end - pos or abs(offset) > 1:
                    raise ValueError(f"An attack offset in bar {i + 1} would cross a boundary.")
                if round((end - edges[k]) * PPQ) <= round(start * PPQ):
                    raise ValueError(f"A note in bar {i + 1} is too short for the new grid.")
                fragment = note.model_copy(
                    update=dict(
                        id=note.id if pos == a else uid(),
                        start=start,
                        duration=end - pos,
                        offset=offset,
                        lyric=note.lyric if pos == a else "",
                        tie=end < z or note.tie,
                    )
                )
                bars[k].notes.append(fragment)
                if len(bars[k].notes) > 8192 or splits > 100_000:
                    raise ValueError("Too many new fragments. Try a longer meter.")
                splits += int(end < z)
                pos = end
                k += 1
    candidate = EnsembleScore.model_validate(
        dict(source.model_dump(exclude={"bars"}), bars=[b.model_dump() for b in bars])
    )
    attacks = _verify(source, candidate)
    return dict(
        score=candidate, attacks=attacks, splits=splits, downbeat=bars[int(bool(request.pickup))].start
    )
