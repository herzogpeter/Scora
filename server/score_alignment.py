"""Bounded score-to-recording alignment. Input bars are already in performance order."""

import math

import numpy as np
from scipy import fft, ndimage

from .music import Project, midi, offsets

SR = 22050


def _features(y, tuning):
    # Cap the frame count even for the longest supported recording, and never
    # materialize the full spectrogram or a second padded copy of the audio.
    hop = max(441, math.ceil(len(y) / 180000))
    frame = 4096
    centers = np.arange(0, len(y), hop)
    chroma = np.zeros((len(centers), 13), dtype=np.float32)
    rms = np.zeros(len(centers))
    flux = np.zeros(len(centers))
    win = np.hanning(frame).astype("float32")
    bins = np.arange(12, 300)
    pc = np.rint(69 + 12 * np.log2(bins * SR / (frame * tuning))).astype(int) % 12
    bank = np.eye(12, dtype="float32")[pc]
    prev = np.zeros(len(bins), dtype="float32")
    for i in range(0, len(centers), 128):
        idx = centers[i : i + 128, None] + np.arange(frame) - frame // 2
        x = y[idx.clip(0, len(y) - 1)]
        x[(idx < 0) | (idx >= len(y))] = 0
        if not np.all(np.isfinite(x)):
            raise ValueError("Invalid audio samples.")
        region = slice(i, i + len(x))
        rms[region] = np.sqrt(np.mean(x[:, frame // 2 - hop // 2 : frame // 2 + hop // 2] ** 2, axis=1))
        mag = np.abs(fft.rfft(x * win, axis=1))[:, bins]
        flux[region] = np.maximum(0, np.diff(mag, axis=0, prepend=prev[None, :])).sum(axis=1)
        prev = mag[-1]
        peaks = mag == ndimage.maximum_filter1d(mag, 3, axis=1)
        chroma[region, :12] = np.sqrt(mag * peaks) @ bank
    active = rms > max(1e-6, 0.03 * np.percentile(rms, 95), 0.002 * rms.max())
    chroma[~active, :12] = 0
    chroma[~active, 12] = 1
    chroma /= np.maximum(1e-8, np.linalg.norm(chroma, axis=1, keepdims=True))

    # A spectral difference at a centered window anticipates a physical attack.
    # Combine it with short-window energy for more precise transient timing.
    def scale(x):
        return np.clip(x / max(1e-8, np.percentile(x, 98), 0.15 * x.max()), 0, 1)

    attack = 0.5 * scale(np.maximum(0, np.diff(rms, prepend=0))) + 0.5 * scale(flux)
    return centers / SR, chroma, attack, np.flatnonzero(active)


def _score(p):
    cuts = np.cumsum([0] + [p.ticks - b.pickup for b in p.bars])
    chroma = np.zeros((cuts[-1], 13), dtype=np.float32)
    attacks = np.zeros(cuts[-1], dtype=bool)
    ties = [None] * 4
    for i, b in enumerate(p.bars):
        for v, part in enumerate(b.parts):
            for t, n in offsets(part):
                continuation = ties[v] == n.p
                ties[v] = n.p if n.tie else None
                if n.p == "R" or t + n.d <= b.pickup:
                    continue
                start = cuts[i] + max(0, t - b.pickup)
                end = cuts[i] + t + n.d - b.pickup
                chroma[start:end, midi(n.p) % 12] = 1
                if not continuation:
                    attacks[start] = True
    chroma[:, 12] = ~chroma.any(axis=1)
    chroma /= np.linalg.norm(chroma, axis=1, keepdims=True)
    return cuts, chroma, attacks


def _warp(score, attacks, features, a, b):
    # One score sixteenth spans 2..8 audio subdivisions around a nominal
    # four. The band bounds both runtime and predecessor storage for long arias.
    times, recorded, flux, _ = features
    n = len(score)
    target = np.linspace(a, b, 4 * n + 1)
    frames = np.rint(target / times[1]).astype(int).clip(0, len(times) - 1)
    width = min(192, 2 * n)
    offsets = np.arange(-width, width + 1)
    steps = np.arange(2, 9)[:, None]
    prev = offsets[None, :] + width + 4 - steps
    valid = (prev >= 0) & (prev < len(offsets))
    prev = prev.clip(0, len(offsets) - 1)
    penalty = 0.018 * (steps - 4) ** 2
    cost = np.full(len(offsets), np.inf)
    cost[width] = 0
    trace = np.empty((n, len(offsets)), dtype=np.uint8)
    columns = np.arange(len(offsets))
    for i, pattern in enumerate(score):
        ends = 4 * (i + 1) + offsets
        lo = max(0, ends[0] - 8)
        hi = min(4 * n, ends[-1]) + 1
        similarity = recorded[frames[lo:hi]] @ pattern
        middle = (ends[None, :] - steps // 2 - lo).clip(0, len(similarity) - 1)
        values = cost[prev] + penalty + (1 - similarity[middle]) * (steps / 4)
        if attacks[i]:
            values -= 0.40 * flux[frames[(ends[None, :] - steps).clip(0, 4 * n)]]
        values[~valid] = np.inf
        choice = values.argmin(axis=0)
        trace[i] = choice
        cost = values[choice, columns]
        cost[(ends < 0) | (ends > 4 * n)] = np.inf
    pos = width
    path = np.empty(n + 1)
    path[n] = b
    for i in range(n - 1, -1, -1):
        pos = prev[trace[i, pos], pos]
        path[i] = target[4 * i + offsets[pos]]
    # Refine the coarse path at full frame resolution. Non-overlapping search
    # regions protect nearby notes and preserve both explicit endpoint anchors.
    for j in np.flatnonzero(attacks[1:]) + 1:
        center = path[j]
        radius = 0.44 * min(center - path[j - 1], path[j + 1] - center)
        lo, hi = np.searchsorted(times, [center - radius, center + radius])
        if hi > lo:
            scores = flux[lo:hi] - 0.32 * ((times[lo:hi] - center) / radius) ** 2
            if scores.max() > 0.15:
                path[j] = times[lo + scores.argmax()]
    return path


def align_score(p: Project, y: np.ndarray, anchors: dict[int, float] | None = None) -> Project:
    """Align a score to mono 22.05 kHz samples. Anchor 1 starts bar 1 and N+1 ends it all."""
    anchors = dict(anchors or {})
    count = len(p.bars)
    duration = y.size / SR
    if y.ndim != 1 or not 0.25 <= duration <= 7200:
        raise ValueError("Expected 0.25 seconds to two hours of mono audio.")
    for number, time in anchors.items():
        if (
            type(number) is not int
            or not 1 <= number <= count + 1
            or not isinstance(time, (float, int))
            or isinstance(time, bool)
            or not math.isfinite(time)
            or not 0 <= time <= duration
        ):
            raise ValueError("Anchor must be a one-based bar boundary inside the recording.")
    cuts, score, attacks = _score(p)
    features = _features(y, p.tuning)
    times, _, _, active = features
    sounding = np.flatnonzero(score[:, 12] == 0)
    signal = bool(len(active) and len(sounding))
    start, end = 0.0, duration
    if signal:
        first = times[active[0]]
        last = min(duration, times[active[-1]] + times[1])
        unit = (last - first) / (sounding[-1] - sounding[0] + 1)
        start = max(0.0, first - sounding[0] * unit)
        end = min(duration, last + (len(score) - 1 - sounding[-1]) * unit)
    # User-specified boundaries always win, including during pre-roll and silence.
    fixed = {i - 1: float(t) for i, t in anchors.items()}
    fixed.setdefault(0, start)
    fixed.setdefault(count, end)
    bounds = sorted(fixed)
    if any(fixed[j] - fixed[i] < 0.101 * (j - i) for i, j in zip(bounds, bounds[1:])):
        if 1 not in anchors:
            fixed[0] = 0.0
        if count + 1 not in anchors:
            fixed[count] = duration
    result = p.model_copy(deep=True)
    result.duration = duration
    beats = int(p.meter[0])
    for i, j in zip(bounds, bounds[1:]):
        a, b = fixed[i], fixed[j]
        if b - a < 0.101 * (j - i):
            raise ValueError("Anchors must increase and leave enough time for each bar.")
        span = slice(cuts[i], cuts[j])
        # A first anchor can explicitly cover the pad before the first sound.
        warp_start = a
        if signal and i == 0 and p.bars[0].pickup and a <= start < b - 0.101 * (j - i):
            warp_start = start
        path = (
            _warp(score[span], attacks[span], features, warp_start, b)
            if signal
            else np.linspace(a, b, cuts[j] - cuts[i] + 1)
        )
        starts = path[cuts[i : j + 1] - cuts[i]]
        if np.min(np.diff(starts)) < 0.101:
            starts = np.linspace(a, b, j - i + 1)
            path = np.interp(np.arange(len(path)), cuts[i : j + 1] - cuts[i], starts)
        result.starts[i : j + 1] = starts.tolist()
        for k in range(i, j):
            left, right = cuts[k : k + 2] - cuts[i]
            tick = np.linspace(left, right, beats + 1)
            phases = (
                np.interp(tick, np.arange(left, right + 1), path[left : right + 1]) - path[left]
            ) / (path[right] - path[left])
            # The score uses a full written bar for a pickup. Extend its pad
            # into available pre-roll without moving an explicit first anchor.
            pad = result.bars[k].pickup
            if k == 0 and pad:
                first, stop = result.starts[:2]
                result.starts[0] = float(
                    anchors.get(1, max(0.0, first - pad * (stop - first) / (right - left)))
                )
                if first > result.starts[0]:
                    positions = np.r_[0, pad + np.arange(right - left + 1)]
                    stamps = np.r_[result.starts[0], path[left : right + 1]]
                    grid = np.linspace(0, p.ticks, beats + 1)
                    phases = (np.interp(grid, positions, stamps) - stamps[0]) / (stop - stamps[0])
            result.bars[k].pulse = phases[1:-1].tolist() if np.min(np.diff(phases)) > 0.021 else []
    return Project.model_validate(result.model_dump())
