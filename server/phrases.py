"""Bounded multi-hypothesis assignment for polyphonic instrumental passages.

Each attack cluster has one-to-one matches plus a private rejection option
per candidate. Competing paths keep independent histories. Delay commitment
until later attacks can resolve an ambiguous entry, crossing or sustained note.
"""

from dataclasses import dataclass, replace
from math import exp

import numpy as np
from scipy.optimize import linear_sum_assignment

from . import lines
from .performance import Hit

_WIDTH = 7
_LOOKAHEAD = 6
_SECONDS = 2.5


@dataclass(frozen=True)
class Line:
    hit: Hit
    pan: float
    brightness: float
    step: int


@dataclass(frozen=True)
class Choice:
    seats: tuple[int, ...]
    margins: tuple[float, ...]


@dataclass
class Path:
    cost: float
    history: dict[int, Line]
    decisions: tuple[Choice, ...]


def _continuity(prev, hit, color):
    gap = hit.start - prev.hit.end
    if gap < -0.115 or hit.start - prev.hit.start < 0.045:
        return np.inf
    if gap >= _SECONDS:
        return 0
    # Stereo evidence follows the individual line in this recording. Absolute
    # pan and orchestra seating conventions never determine an instrument.
    jump = hit.pitch - prev.hit.pitch
    motion = min(1.3, 0.066 * abs(jump))
    if prev.step and abs(prev.step) <= 7:
        motion += min(0.24, 0.025 * abs(jump - prev.step)) - 0.10
    color_change = 1.78 * abs(color.pan - prev.pan) + 0.80 * abs(color.brightness - prev.brightness)
    return exp(-max(gap, 0) * 1.7) * (motion + color_change - 0.50) + (0.47 if gap < -0.045 else 0)


def _alternatives(cost, total):
    """Seek the best path differing at each decision via constrained re-solves.

    The pool is a bounded approximation. A runner-up can change several linked
    assignments in order to free a seat for another note.
    """

    def solve():
        rows, cols = linear_sum_assignment(cost)
        return tuple(cols.tolist()), float(cost[rows, cols].sum())

    best, score = solve()
    options = {best: score}
    margins = [float("inf")] * len(best)
    for i, j in enumerate(best):
        if j >= total and not np.isfinite(cost[i, :total]).any():
            continue
        value = cost[i, j]
        cost[i, j] = np.inf
        try:
            other, amount = solve()
        finally:
            cost[i, j] = value
        options[other] = amount
        margins[i] = max(0, amount - score)
    for seats, amount in sorted(options.items(), key=lambda item: item[1])[:_WIDTH]:
        # For changed decisions let the full phrase, rather than the worse
        # immediate score, determine confidence.
        local = tuple(m if a == b else 0.0 for m, a, b in zip(margins, seats, best, strict=True))
        yield Choice(seats, local), amount


def _advance(paths, group, colors, tracks, centers, prior, ordered):
    total = len(tracks)
    width = len(group)
    base = np.full((width, total + width), np.inf)
    for i, (hit, color) in enumerate(zip(group, colors, strict=True)):
        base[i, total + i] = 1.22 + 2.2 * hit.confidence
        for j, track in enumerate(tracks):
            if not track.low <= hit.pitch <= track.high:
                continue
            register = centers.get(
                track.id, centers.get(track.id.split("_")[0], (track.high + track.low) / 2)
            )
            base[i, j] = abs(hit.pitch - register) / max(10, 0.47 * (track.high - track.low))
            if ordered and width > 1 and total > 1:
                base[i, j] += min(1, width / total) * abs(i / (width - 1) - j / (total - 1))
            if prior:
                # Preserve source identity for the cached acoustic evidence.
                base[i, j] += prior(track, hit, color)
    options = []
    for path in paths:
        cost = base.copy()
        for j, prev in path.history.items():
            for i, (hit, color) in enumerate(zip(group, colors, strict=True)):
                if cost[i, j] != np.inf:
                    cost[i, j] += _continuity(prev, hit, color)
        for choice, amount in _alternatives(cost, total):
            options.append((path.cost + amount, path, choice))
    paths = []
    for amount, path, choice in sorted(options, key=lambda opt: opt[0])[:_WIDTH]:
        history = path.history.copy()
        for seat, hit, color in zip(choice.seats, group, colors, strict=True):
            if seat >= total:
                continue
            prev = history.get(seat)
            if prev and hit.start - prev.hit.end < 0.8:
                history[seat] = Line(
                    hit,
                    0.68 * color.pan + 0.32 * prev.pan,
                    0.72 * color.brightness + 0.28 * prev.brightness,
                    hit.pitch - prev.hit.pitch,
                )
            else:
                history[seat] = Line(hit, color.pan, color.brightness, 0)
        paths.append(Path(amount, history, (*path.decisions, choice)))
    return paths


def assign(
    hits, tracks, y, tuning, stereo=None, *, centers=None, prior=None, ordered=False
) -> list[Hit]:
    """Track paths across the next six groups or 2.5 seconds, whichever comes first."""
    if not tracks:
        return []
    paths = [Path(0, {}, ())]
    pending = []
    result = []
    previous = {}

    def commit():
        best = paths[0]
        selection = best.decisions[0]
        group = pending.pop(0)
        for i, (hit, j) in enumerate(zip(group, selection.seats, strict=True)):
            if j >= len(tracks):
                continue
            # A pruning decision is not proof. Retain the local margin when
            # no competitor survived. Limit the confidence gained from context.
            gap = next((p.cost - best.cost for p in paths[1:] if p.decisions[0].seats[i] != j), None)
            local = selection.margins[i]
            margin = local if gap is None else min(local + 0.65, max(0, gap))
            certainty = 0.49 + 0.51 * (1 - exp(-margin * 1.7))
            new = replace(
                hit,
                track=tracks[j].id,
                confidence=hit.confidence * certainty,
                alternatives=[dict(a) for a in hit.alternatives],
            )
            if j in previous and previous[j].end > hit.start:
                previous[j].end = hit.start
            previous[j] = new
            result.append(new)
        return [
            Path(p.cost - best.cost, p.history, p.decisions[1:])
            for p in paths
            if p.decisions[0].seats == selection.seats
        ]

    for group in lines.clusters(hits):
        while pending and min(h.start for h in group) - min(h.start for h in pending[0]) > _SECONDS:
            paths = commit()
        colors = [lines.features(h, y, tuning, stereo) for h in group]
        paths = _advance(paths, group, colors, tracks, centers or {}, prior, ordered)
        pending.append(group)
        if len(pending) > _LOOKAHEAD:
            paths = commit()
    while pending:
        paths = commit()
    return sorted((h for h in result if h.end > h.start), key=lambda h: (h.start, h.pitch))


def connected(notes):
    """Require a plausible continuing line before applying a motion prior to a passage."""
    tails = {}
    for h in sorted(notes, key=lambda h: h.start):
        last, count = tails.get(h.track, (None, 0))
        if last is None or h.start - last.end > 0.35 or not 0 < abs(h.pitch - last.pitch) <= 7:
            count = 0
        if count >= 3:
            return True
        tails[h.track] = (h, count + 1)
    return False


def adaptive(hits, tracks, y, tuning, stereo=None, **kwargs):
    """Use independent evidence through sparse attacks. Never bridge a long rest."""
    from .lines import assign as local

    # Duplicate desks share an instrumental register, not a trajectory.
    if kwargs.get("centers"):
        centers = kwargs["centers"]
        kwargs["centers"] = {
            t.id: centers[t.id.split("_")[0]] for t in tracks if t.id.split("_")[0] in centers
        }
    passages = []
    edge = -np.inf
    for h in sorted(hits, key=lambda h: h.start):
        if h.start - edge > 0.6:
            passages.append([])
        passages[-1].append(h)
        edge = max(h.end, edge)
    output = []
    for segment in passages:
        baseline = local(segment, tracks, y, tuning, stereo, **kwargs)
        if connected(baseline):
            revised = assign(segment, tracks, y, tuning, stereo, **kwargs)

            # Only let motion override the local evidence if the changed
            # instrument itself takes part in a continuing melodic line.
            def events(notes):
                return {(h.start, h.pitch, h.track) for h in notes}

            changed = {t for _, _, t in events(baseline) ^ events(revised)}
            if any(
                connected(h for h in choice if h.track in changed) for choice in (baseline, revised)
            ):
                baseline = revised
        output.extend(baseline)
    return output
