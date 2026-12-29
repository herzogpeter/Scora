"""Track instrument lines through sustained polyphony without duplicating evidence.

A minimum-cost assignment is solved for each attack cluster. Each candidate
may instead remain unassigned and each occupied line stays reserved. Pan is
learned from earlier notes in this recording, never assumed from seating.
"""

from dataclasses import dataclass, replace
from math import exp

import numpy as np
from scipy.fft import rfft
from scipy.optimize import linear_sum_assignment

from . import keyboard, profiles
from .keyboard import SR
from .performance import Hit


@dataclass(frozen=True)
class Color:
    pan: float = 0.0
    brightness: float = 0.0
    sustain: float = 0.0


def features(hit, y, tuning, stereo=None):
    """Measure partial balance and change in fundamental strength over the note."""
    a, b = round(hit.start * SR), min(round(hit.end * SR), len(y))
    width = min(3072, (b - a) // 2)
    if width < 64:
        return Color()
    source = stereo if stereo is not None else y[:, None]
    size = 4096
    ratio = tuning * 2 ** ((hit.pitch - 69) / 12) * size / SR
    bins = ratio * np.arange(1, 6)
    valid = bins < size / 2 - 1
    bins = bins[valid]
    if not len(bins):
        return Color()
    win = np.hanning(width).astype(np.float32)[:, None]
    # Sample each peak in a small band to tolerate natural detuning.
    samples = np.rint(bins[:, None] * [0.982, 1, 1.018]).astype(int).clip(1, size // 2)

    def read(t):
        fft = abs(rfft(source[t : t + width] * win, n=size, axis=0))
        return fft[samples].max(axis=1)

    attack = read(a)
    # Preserve a little space at the release, where a reverb tail or a
    # neighbouring attack can otherwise dominate the sustain estimate.
    tail = read(min(b - width, a + round(0.71 * (b - a - width))))
    partials = (attack + tail).mean(axis=1)
    brightness = float(partials[1:].sum() / (1e-7 + partials.sum()))
    sustain = min(1.0, float(tail[0].sum() / (1e-7 + attack[0].sum())))
    pan = 0.0
    if stereo is not None:
        # Reduce interference from adjacent instruments' fundamentals.
        left, right = ((attack + tail) / np.arange(1, len(bins) + 1)[:, None] ** 2).sum(axis=0)
        pan = float((right - left) / (right + left + 1e-7))
    return Color(pan, brightness, sustain)


def clusters(hits, tolerance=0.044):
    """Group nearly simultaneous attacks. Keep repeated notes as separate attacks."""
    ordered = sorted(hits, key=lambda n: (n.start, -n.pitch))
    group = []
    seen = set()
    for hit in ordered:
        if group and (hit.start - group[0].start > tolerance or hit.pitch in seen):
            yield sorted(group, key=lambda h: -h.pitch)
            group = []
            seen = set()
        group.append(hit)
        seen.add(hit.pitch)
    if group:
        yield sorted(group, key=lambda h: -h.pitch)


def _match(cost):
    """Yield the winning edges with their *global* replacement costs."""
    row, col = linear_sum_assignment(cost)
    objective = cost[row, col].sum()
    line_count = cost.shape[1] - cost.shape[0]
    for i, j in zip(row, col):
        if j >= line_count:
            continue
        old = cost[i, j]
        cost[i, j] = np.inf
        a, b = linear_sum_assignment(cost)
        margin = cost[a, b].sum() - objective
        cost[i, j] = old
        yield int(i), int(j), max(0.0, float(margin))


def assign(hits, tracks, y, tuning, stereo=None, *, centers=None, prior=None, ordered=True):
    """Match attacks jointly to available staves, enforcing ranges and continuity.

    Optional centers are sounding MIDI by track ID. A family-specific prior
    may add a cost for each (track, hit, color). Unordered ensembles disable
    pitch rank entirely. No event is copied just to fill an absent part.
    """
    centers = centers or {}
    last = {}
    result = []
    total = len(tracks)
    for group in clusters(hits):
        width = len(group)
        cost = np.full((width, total + width), np.inf)
        colors = [features(h, y, tuning, stereo) for h in group]
        for i, h in enumerate(group):
            # Every candidate has a private skip option so the solver never
            # has to force an out-of-range note onto an instrument.
            cost[i, total + i] = 1.22 + 2.2 * h.confidence
            for j, t in enumerate(tracks):
                if not t.low <= h.pitch <= t.high:
                    continue
                center = centers.get(t.id, (t.low + t.high) / 2)
                value = abs(h.pitch - center) / max(10, 0.47 * (t.high - t.low))
                previous = last.get(t.id)
                continuity = 0.0
                if previous:
                    prior_hit, prior_color = previous
                    gap = h.start - prior_hit.end
                    if gap < -0.115:
                        continue
                    continuity = exp(-max(0, gap) * 1.9)
                    jump = abs(h.pitch - prior_hit.pitch)
                    value += continuity * (
                        min(1.4, 0.072 * jump)
                        + 1.44 * abs(colors[i].pan - prior_color.pan)
                        + 0.45 * abs(colors[i].brightness - prior_color.brightness)
                        - 0.46
                    )
                    if gap < -0.045:
                        value += 0.45
                if ordered and width > 1 and total > 1:
                    # A prior, not an ordering constraint. Independent stereo
                    # evidence can carry a part through a register crossing.
                    weight = min(1, width / total) * (1.2 - 0.73 * continuity)
                    value += weight * abs(i / (width - 1) - j / (total - 1))
                if prior is not None:
                    value += prior(t, h, colors[i])
                cost[i, j] = value
        for i, j, margin in _match(cost):
            hit, t = group[i], tracks[j]
            certainty = 0.49 + 0.51 * (1 - exp(-margin * 1.7))
            assigned = replace(hit, track=t.id, confidence=hit.confidence * certainty)
            if t.id in last:
                old, _ = last[t.id]
                # Only trim short neural release overhangs. Longer notes
                # excluded this track from the assignment above.
                if old.end > assigned.start:
                    old.end = assigned.start
            result.append(assigned)
            last[t.id] = assigned, colors[i]
    return sorted((h for h in result if h.end > h.start), key=lambda h: (h.start, h.pitch))


def _romantic(hits, y, tuning, stereo):
    """Reserve a sustained melody only when its envelope supports a bowed line."""
    violin = []
    accompaniment = []
    for group in clusters(hits):
        options = []
        for index, h in enumerate(group):
            if not 55 <= h.pitch <= 103 or h.end - h.start < 0.115:
                continue
            color = features(h, y, tuning, stereo)
            connected = bool(
                violin
                and -0.08 <= h.start - violin[-1].end < 0.45
                and abs(h.pitch - violin[-1].pitch) <= 7
            )
            if violin and violin[-1].end > h.start + 0.08:
                continue
            quality = color.sustain + 0.18 * connected + 0.09 * color.brightness - 0.11 * index
            if quality >= 0.68:
                options.append((quality, index))
        selected = max(options)[1] if options else None
        for index, h in enumerate(group):
            if index == selected:
                if violin:
                    violin[-1].end = min(violin[-1].end, h.start)
                violin.append(replace(h, track="vn1", confidence=h.confidence * 0.81))
            else:
                accompaniment.append(h)
    piano = keyboard.hands(sorted(accompaniment, key=lambda n: n.start))
    return sorted(violin + piano, key=lambda h: (h.start, h.pitch))


def detect(frames, y, tuning, profile, stereo=None) -> list[Hit]:
    if profile not in {"chamber", "satb", "renaissance", "romantic"}:
        raise ValueError("Choose a string quartet, vocal ensemble or Romantic profile.")
    hits = keyboard.candidates(frames, y, tuning)
    if profile in {"satb", "renaissance"}:
        from .legato import smooth

        hits = smooth(hits, y, tuning)
    if profile == "romantic":
        return _romantic(hits, y, tuning, stereo)
    centers = (
        {"vn1": 76, "vn2": 67, "va": 60, "vc": 48}
        if profile == "chamber"
        else {"s": 72, "a": 64, "t": 56, "b": 46}
    )
    return assign(hits, profiles.tracks(profile), y, tuning, stereo, centers=centers)
