"""Align a supplied ensemble edition in performance order and locate differences.

Comparison is between two interpretations. Neither side supplies ground truth.
"""

from bisect import bisect_left, bisect_right
from collections import defaultdict
from dataclasses import dataclass

import numpy as np

from .ensemble import EnsembleNote, EnsembleScore, Track
from .ensemble_export import PPQ, _performed
from .score_alignment import SR, _features, _warp


@dataclass(slots=True)
class _Event:
    bar: int
    note: EnsembleNote
    part: Track
    start: float
    stop: float
    quarter: float

    @property
    def duration(self):
        return self.stop - self.start


def _events(score, nominal=False):
    """Collapse only contiguous ties on the same desk, pitch and voice."""
    if sum(len(b.notes) for b in score.bars) > 120_000:
        raise ValueError("Select a shorter passage with at most 120,000 notes per score.")
    parts = {t.id: t for t in score.tracks if t.family != "drums" and t.clef != "percussion"}
    events, pending, edges = [], {}, [0.0]
    tick = 0
    for i, b in enumerate(score.bars):
        if nominal:
            b = b.model_copy(update={"pulses": []})
            left = edges[-1]
            scale = 60 / b.bpm
        else:
            left = b.start
            scale = (b.end - left) / b.quarters
        edges.append(left + b.quarters * scale)
        for n in sorted(b.notes, key=lambda n: n.start):
            if n.track not in parts:
                continue
            key = n.track, n.pitch, n.voice, n.cents
            event = pending.pop((*key, tick + round(n.start * PPQ)), None)
            stop = left + scale * (_performed(b, n.start + n.duration) / PPQ)
            if event is None:
                start = left + scale * (_performed(b, n.start + n.offset) / PPQ)
                event = _Event(i, n, parts[n.track], start, stop, scale)
                events.append(event)
            else:
                event.stop = stop
            if n.tie:
                pending[(*key, tick + round((n.start + n.duration) * PPQ))] = event
        tick += round(b.quarters * PPQ)
    return sorted(events, key=lambda e: e.start), np.asarray(edges)


def _patterns(events, length, size):
    # A difference array bounds the cost of long, overlapping held tones.
    counts = np.zeros((size + 1, 12), np.int32)
    attacks = np.zeros(size, bool)
    for e in events:
        a = min(size - 1, round(size * e.start / length))
        z = min(size, max(a + 1, round(size * e.stop / length)))
        pc = round(e.note.pitch + e.note.cents / 100) % 12
        counts[a, pc] += 1
        counts[z, pc] -= 1
        attacks[a] = True
    chroma = np.zeros((size, 13), np.float32)
    chroma[:, :12] = np.cumsum(counts[:-1], axis=0) > 0
    chroma[:, 12] = ~chroma.any(axis=1)
    chroma /= np.linalg.norm(chroma, axis=1, keepdims=True)
    return chroma, attacks


def align(
    score: EnsembleScore, y: np.ndarray, anchors: dict[int, float] | None = None
) -> EnsembleScore:
    """Anchor 1 is the first bar start and N+1 the final release, in seconds."""
    duration = y.size / SR
    if y.ndim != 1 or not 0.25 <= duration <= 7200:
        raise ValueError("Expected 0.25 seconds to two hours of mono audio.")
    count = len(score.bars)
    fixed = {}
    for i, t in (anchors or {}).items():
        if (
            type(i) is not int
            or not 1 <= i <= count + 1
            or type(t) not in (float, int)
            or not 0 <= t <= duration
        ):
            raise ValueError("Anchors must be one-based bar boundaries inside the recording.")
        fixed[i - 1] = float(t)
    events, clock = _events(score, nominal=True)
    # Sample the nominal tempo map uniformly in seconds. Interpolate its exact
    # bar and beat positions later, avoiding accumulated meter rounding error.
    size = min(64000, max(count, round(sum(b.quarters * 4 for b in score.bars))))
    patterns, attacks = _patterns(events, clock[-1], size)
    features = _features(y, score.tuning)
    times, _, _, active = features
    signal = bool(events and len(active))
    start, end = 0.0, duration
    if signal:
        first, last = events[0].start, max(e.stop for e in events)
        left, right = times[active[0]], min(duration, times[active[-1]] + times[1])
        if last > first:
            rate = (right - left) / (last - first)
            start = max(0.0, float(left - first * rate))
            end = min(duration, float(right + (clock[-1] - last) * rate))
    # Only use the distance to the adjacent anchor. A cue in the second
    # measure of a long score must not pull bar one back into a pre-roll.
    if 0 not in fixed:
        first_bound = min(fixed, default=count)
        fixed[0] = start if start + 0.02 * first_bound <= fixed.get(first_bound, end) else 0.0
    if count not in fixed:
        last_bound = max(fixed)
        fixed[count] = end if end >= fixed[last_bound] + 0.02 * (count - last_bound) else duration
    result = score.model_copy(deep=True)
    bounds = sorted(fixed)
    for i, j in zip(bounds, bounds[1:]):
        a, b = fixed[i], fixed[j]
        if b - a < 0.02 * (j - i):
            raise ValueError("Anchors must increase and leave time for each measure.")
        lo, hi = np.rint(size * clock[[i, j]] / clock[-1]).astype(int)
        path = (
            _warp(patterns[lo:hi], attacks[lo:hi], features, a, b)
            if signal and hi > lo and patterns[lo:hi, :12].any()
            else np.array([a, b])
        )
        axis = np.linspace(clock[i], clock[j], len(path))
        for k in range(i, j):
            bar = result.bars[k]
            beats = int(bar.meter.split("/")[0])
            stamps = np.interp(np.linspace(clock[k], clock[k + 1], beats + 1), axis, path)
            bar.start, bar.end = float(stamps[0]), float(stamps[-1])
            bar.pulses = ((stamps[1:-1] - bar.start) / (bar.end - bar.start)).tolist()
    return result


def _staff(a, b):
    # Desk order and part identifiers are not portable between editions.
    if a.program == b.program or any(t.family == "other" and not t.program for t in (a, b)):
        return False
    if a.family == b.family and a.family in {"voice", "piano", "guitar"}:
        return False
    return True


def _candidate(a, b):
    skew = abs(a.start - b.start)
    delta = abs(a.note.pitch - b.note.pitch + (a.note.cents - b.note.cents) / 100)
    staff = _staff(a.part, b.part)
    if delta > 0.5 and (staff or skew > 0.14 or (delta > 5 and abs(delta - 12) > 0.5)):
        return None
    return (
        skew
        + 0.08 * staff
        + 0.025 * (a.note.voice != b.note.voice)
        + 0.06 * min(1, abs(a.duration - b.duration))
        + (0.16 + 0.018 * delta if delta > 0.5 else 0)
    )


def _pairs(left, right):
    """Bound candidate generation by the local attack window, never the full matrix."""
    starts = [e.start for e in right]
    costs = []
    comparisons = 0
    for i, e in enumerate(left):
        window = min(0.45, max(0.18, 0.65 * e.quarter))
        lo, hi = bisect_left(starts, e.start - window), bisect_right(starts, e.start + window)
        comparisons += hi - lo
        if comparisons > 2_000_000:
            raise ValueError("Select a shorter passage for this density of notes.")
        for j in range(lo, hi):
            cost = _candidate(e, right[j])
            if cost is not None:
                costs.append((cost, i, j))
                if len(costs) > 450_000:
                    raise ValueError("Too many simultaneous candidates. Compare a shorter passage.")
    pairs, used = {}, set()
    for _, i, j in sorted(costs):
        if i not in pairs and j not in used:
            pairs[i] = j
            used.add(j)
    return pairs, used


def _mark(e):
    mark = e.note.technique.strip().lower()
    return mark if mark in {"trill", "turn", "mordent", "appoggiatura", "grace"} else ""


def _ornaments(events):
    """Short stepwise decorations are only candidates, never automatic corrections."""
    lanes = defaultdict(list)
    ornaments = set()
    for e in events:
        lanes[e.note.track, e.note.voice].append(e)
        if _mark(e):
            ornaments.add(e.note.id)
    for lane in lanes.values():
        for a, b in zip(lane, lane[1:]):
            if 1 <= abs(a.note.pitch - b.note.pitch) <= 2 and abs(a.stop - b.start) < 0.065:
                for n in (a, b):
                    if n.duration <= min(0.18, 0.36 * n.quarter):
                        ornaments.add(n.note.id)
    return ornaments


def differences(aligned: EnsembleScore, draft: EnsembleScore) -> list[dict]:
    """Conservative one-to-one matches in recording time, independent of bar numbers."""
    left, _ = _events(aligned)
    right, _ = _events(draft)
    pairs, used = _pairs(left, right)
    expected_starts = [b.start for b in aligned.bars]
    observed_starts = [b.start for b in draft.bars]
    rows = []

    def report(kind, a=None, b=None):
        when = (a or b).start
        rows.append(
            dict(
                kind=kind,
                bar=a.bar if a else max(0, bisect_right(expected_starts, when) - 1),
                draft_bar=b.bar if b else max(0, bisect_right(observed_starts, when) - 1),
                expected=a.note.id if a else None,
                observed=b.note.id if b else None,
                seconds=when,
            )
        )

    ornaments = _ornaments(left)
    for i, a in enumerate(left):
        if i not in pairs:
            report("ornament" if a.note.id in ornaments else "missing", a)
            continue
        b = right[pairs[i]]
        if abs(a.note.pitch - b.note.pitch + (a.note.cents - b.note.cents) / 100) > 0.5:
            report("pitch", a, b)
        if _mark(a) != _mark(b):
            report("ornament", a, b)
        if _staff(a.part, b.part):
            report("staff", a, b)
        if a.note.voice != b.note.voice:
            report("voice", a, b)
        if abs(a.start - b.start) > max(0.055, min(0.1, 0.15 * a.quarter)):
            report("timing", a, b)
        if abs(a.duration - b.duration) > max(0.085, 0.22 * a.duration):
            report("duration", a, b)
    ornaments = _ornaments(right)
    for j, b in enumerate(right):
        if j not in used:
            report("ornament" if b.note.id in ornaments else "extra", b=b)
    return sorted(rows, key=lambda row: row["seconds"])
