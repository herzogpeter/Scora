"""Infer written releases from pitch-specific acoustic transitions and local pulse.

Keep the source detections untouched. A quiet sound may be a held piano note
while sustained pedal can outlive a written attack. Avoid inferring either
from amplitude alone. In ambiguous passages retain the original endpoint.
"""

from bisect import bisect_right
from collections import defaultdict
from dataclasses import replace

import numpy as np
from scipy.fft import rfft

from .audio import SR
from .pulse import warp


def _root(h, tuning):
    return tuning * 2 ** ((h.pitch + h.cents / 100 - 69) / 12)


def _continuous(a, b, y, tuning):
    """A repeated note should have fresh evidence at its own pitch.

    Check partial phase continuity and amplitude through a suspected split.
    A new attack elsewhere in a chord can trigger several false onsets.
    """
    if a.end - a.start < 0.085 or b.end - b.start < 0.085 or abs(a.end - b.start) > 0.043:
        return False
    hz = _root(a, tuning)
    width = round(SR * min(0.072, max(0.032, 6 / hz)))
    i = round(b.start * SR)
    if i < width or i + width > len(y):
        return False
    sample = y[i - width : i + width]
    partial = hz * np.arange(1, 4)[:, None]
    osc = np.exp((-2j * np.pi / SR) * partial * np.arange(2 * width))
    offsets = [0, width // 2, width]
    win = np.hanning(width)
    phasors = np.array([(osc[:, j : j + width] * win) @ sample[j : j + width] for j in offsets])
    level = abs(phasors)
    if level[0, 0] < max(1e-5 * width, 0.045 * np.linalg.norm(sample) * np.sqrt(width)):
        return False
    # Consider only supported partials, not the whole mix or the attack of
    # an unrelated note. Abrupt phase changes or a distinct dip retain repeats.
    strong = (level[0] > 0.20 * level[0, 0]) & (level[-1] > 0.20 * level[0, 0])
    if not strong[0] or level[:, 0].min() < 0.72 * level[0, 0]:
        return False
    angles = np.angle(phasors[1:] * phasors[:-1].conj())
    stable = (abs(angles).max(axis=0) < 0.51) & (level[-1] <= 1.13 * level[0])
    if stable[0] and np.mean(abs(angles[:, strong])) < 0.5:
        return True
    # A newly entering low tone can disturb the fundamental of a held
    # upper note. Also check the higher partials for an uninterrupted decay.
    return bool(
        strong.sum() >= 2 and (strong & stable).sum() >= 2 and level[-1, 0] < 1.55 * level[0, 0]
    )


def _merge(hits, y, tuning):
    groups = defaultdict(list)
    for h in sorted(hits, key=lambda x: x.start):
        lane = groups[h.track, h.voice, h.pitch, h.cents]
        if lane:
            a = lane[-1]
            # A short low-confidence echo immediately before a strong attack
            # is discarded only when its own frequency is effectively absent.
            if (
                not a.technique
                and a.end - a.start < 0.15
                and abs(h.start - a.end) < 0.025
                and a.confidence < 0.46
                and h.confidence > 0.67
            ):
                ts = np.array([a.start + 0.015, (a.start + a.end) / 2, h.start + 0.055])
                energy = _trace(y, _root(h, tuning), ts)
                if energy[2] > 0.0003 and max(energy[:2]) < 0.025 * energy[2]:
                    lane.pop()
        if lane and not lane[-1].technique and not h.technique and _continuous(lane[-1], h, y, tuning):
            lane[-1].end = max(lane[-1].end, h.end)
        else:
            lane.append(h)
    return sorted((h for group in groups.values() for h in group), key=lambda h: (h.start, h.pitch))


def _clock(bars, starts, t, division):
    """Nearest notated position and local cell width in performed seconds."""
    i = max(0, bisect_right(starts, t) - 1)
    bar = bars[i]
    scale = (bar.end - bar.start) / bar.quarters
    q = warp(bar, (t - bar.start) / scale, inverse=True)
    cell = 1 / division
    grid = min(bar.quarters, max(0, round(q * division) * cell))
    dt = warp(bar, min(bar.quarters, grid + cell)) - warp(bar, max(0, grid - cell))
    covered = min(bar.quarters, grid + cell) - max(0, grid - cell)
    return bar.start + scale * warp(bar, grid), scale * dt * cell / covered


def _trace(y, hz, times):
    """Measure the fundamental at several instants and discount nearby noise."""
    n = round(SR * min(0.140, max(0.054, 10 / hz)))
    first = np.rint(times * SR).astype(int) - n // 2
    indices = first[:, None] + np.arange(n)
    x = y[indices.clip(0, len(y) - 1)] * ((indices >= 0) & (indices < len(y)))
    spectrum = abs(rfft(x * np.hanning(n).astype(np.float32), n=4096, axis=1)) / n
    k = round(hz * 4096 / SR)
    side = max(round(k * 0.060), round(1.7 * 4096 / n))
    if k <= side or k + side >= spectrum.shape[1]:
        return np.zeros(len(times))
    radius = max(1, round(k * 0.018))
    direct = spectrum[:, k - radius : k + radius + 1].max(axis=1)
    floor = spectrum[:, [k - side, k + side]].mean(axis=1)
    return np.maximum(0, direct - 0.66 * floor)


def _release(h, y, tuning, cell, stop, percussive):
    """Find a sharp fall near the detector's proposed end, after any decay.

    Normalize within the neighbourhood of each change so a soft fade is
    distinguishable from the much steeper release of a damped note.
    """
    step = min(0.025, max(0.012, cell * 0.15))
    left = max(h.start + 0.035, h.end - min(0.28, 2 * cell))
    right = min(stop, h.end + min(0.50, 2.7 * cell), len(y) / SR)
    if right - left < 4 * step:
        return None
    times = np.arange(left, right + step * 0.5, step)
    level = _trace(y, _root(h, tuning), times)
    peak = level.max()
    if peak < 0.00018:
        return None
    # Endpoints need a stable tone before and a sustained drop afterwards.
    before = np.minimum(level[:-4], level[1:-3])
    after = np.maximum(level[3:-1], level[4:])
    valid = (before > max(0.0001, 0.12 * peak)) & (after < 0.26 * before)
    # A distant pitch cutting out can leak broadband energy over one window.
    valid[0] = False
    valid[1:] &= level[:-5] > 0.35 * before[1:]
    if not valid.any():
        return None
    idx = np.flatnonzero(valid) + 2
    # Prefer the midpoint of the release ramp and a nearby acoustic edge.
    choice = np.argmin(abs(level[idx] / before[idx - 2] - 0.5) + 0.65 * abs(times[idx] - h.end))
    j = idx[choice]
    if times[j] > h.end:
        # Avoid jumping a rest to the release of an unrelated entry.
        mid = level[(times > h.end - step) & (times < times[j] - step)]
        if len(mid) and mid.min() < 0.17 * before[j - 2]:
            return None
    return float(times[j] + (0.010 if percussive else 0.014))


def refine(hits, bars, tracks, profile, y, tuning, division):
    """Copy hypotheses and make conservative acoustic corrections before notation."""
    out = [replace(h, alternatives=[dict(a) for a in h.alternatives]) for h in hits]
    if profile not in {"piano", "orchestra"} or not bars or not out or not len(y):
        return out
    parts = {t.id: t for t in tracks}
    if profile == "piano":
        out = _merge(out, y, tuning)
    starts = [b.start for b in bars]
    following = {}
    for h in reversed(sorted(out, key=lambda n: n.start)):
        part = parts.get(h.track)
        if (
            not part
            or part.family == "drums"
            or h.technique in ("possible unison", "staccato", "pedal")
        ):
            continue
        percussive = part.family == "piano" or part.program in {46, 47}
        lane = (h.track, h.voice, h.pitch if percussive else None)
        next_start = following.get(lane, float("inf"))
        following[lane] = h.start
        if h.end - h.start < 0.10:
            continue
        old_grid, cell = _clock(bars, starts, h.end, division)
        release = _release(h, y, tuning, cell, next_start, percussive)
        if release is None or release <= h.start + 0.04 or release > next_start + 0.015:
            continue
        new_grid, _ = _clock(bars, starts, release, division)
        # A strong edge must favor a different written position. Ignore
        # movement within a grid cell and avoid ambiguous half-cell changes.
        if abs(old_grid - new_grid) < 0.001 or abs(release - new_grid) > 0.38 * cell:
            continue
        h.end = min(release, next_start, len(y) / SR)
    return out
