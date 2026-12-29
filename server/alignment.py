"""Tempo hypotheses, variable beat clocks and attack-aware timing for audio-only drafts."""

import math

import numpy as np
from scipy import ndimage, signal


def _features(y, sr):
    if sr < 100 or y.ndim != 1 or not len(y):
        raise ValueError("Expected a nonempty mono recording.")
    hop = round(sr / 100)
    dt = hop / sr
    win = np.hanning(hop * 4).astype("float32")
    env = np.zeros((len(y) + hop - 1) // hop)
    rms = np.zeros_like(env)
    prev = 0
    for a in range(0, len(env), 512):
        idx = (a + np.arange(min(512, len(env) - a)))[:, None] * hop + np.arange(len(win)) - hop * 2
        x = y[idx.clip(0, len(y) - 1)]
        x[(idx < 0) | (idx >= len(y))] = 0
        if not np.isfinite(x).all():
            raise ValueError("Expected finite audio samples.")
        amp = np.log1p(6 * abs(np.fft.rfft(x * win)))
        diff = np.diff(amp, axis=0, prepend=np.broadcast_to(prev, amp[:1].shape))
        env[a : a + len(x)] = np.maximum(0, diff).mean(axis=1)
        rms[a : a + len(x)] = np.sqrt(np.mean(x * x, axis=1))
        prev = amp[-1:]
    peaks, _ = signal.find_peaks(
        np.r_[0.0, env, 0.0], distance=6, prominence=max(0.003, np.percentile(env, 90) * 0.22)
    )
    peaks = peaks - 1
    levels = np.minimum(1, env[peaks] / (0.005 + 2 * ndimage.uniform_filter1d(env, 101)[peaks]))
    mask = rms > max(1e-6, rms.max() * 0.003, np.percentile(rms, 85) * 0.045)
    return env, dt, peaks * dt, levels, mask


def _scores(env, dt, bpms):
    # Normalize local levels so one loud transient cannot set the entire tempo.
    x = env / np.sqrt(0.005 + ndimage.uniform_filter1d(env, 251))
    x = x - x.mean()
    ac = signal.correlate(x, x, mode="full")[len(x) - 1 :]
    if ac[0] < 1e-8:
        return np.zeros(len(bpms))
    ac = ndimage.gaussian_filter1d(ac / ac[0], 1.0)
    period = 60 / (bpms * dt)

    def value(ratio):
        return np.interp(period * ratio, np.arange(len(ac)), ac, right=0)

    return value(1) + 0.32 * value(2) + 0.12 * value(3) + 0.12 * value(4) + 0.1 * value(0.5)


def tempo_candidates(y, sr):
    """Quarter-note BPM candidates. Half/double ambiguities remain visible."""
    env, dt, _, _, _ = _features(y, sr)
    bpms = np.arange(25, 241)
    scores = _scores(env, dt, bpms)
    # A weak log-tempo prior avoids treating every subdivision as a beat.
    scores *= np.exp(-0.4 * np.log2(bpms / 105) ** 2)
    if scores.max() < 0.01:
        return [72]
    best = int(bpms[scores.argmax()])
    options = [best]
    for k in np.argsort(-scores):
        bpm = int(bpms[k])
        if scores[k] < 0.15 * scores.max() or len(options) >= 3:
            break
        if all(abs(bpm / other - 1) > 0.09 for other in options):
            options.append(bpm)
    for bpm in (round(best / 2), best * 2):
        if 25 <= bpm <= 240 and all(abs(bpm / other - 1) > 0.065 for other in options):
            options.append(bpm)
    return options


def _clock(features, a, b, unit):
    """Return times and cumulative unquantized beats between two hard anchors."""
    env, dt, times, _, mask = features
    attacks = times[(times > a + 0.45 * unit) & (times < b - 0.3 * unit)]
    # A clear stream with one attack per beat directly exposes tempo ramps.
    # Allow a long silence to lengthen one pulse instead of inventing bars.
    gaps = np.diff(np.r_[a, attacks])
    if len(gaps) >= 3 and np.all(gaps > 0.51 * unit) and np.mean(gaps < 1.55 * unit) > 0.75:
        expected = np.median(gaps[-4:])
        tail = (b - attacks[-1]) / expected
        if 0.65 < tail < 1.35:
            tail = 1
        increments = np.maximum(1, np.rint(gaps / unit))
        increments[gaps > 2.75 * unit] = 1
        return np.r_[a, attacks, b], np.r_[0, np.cumsum(increments), increments.sum() + tail]

    # Estimate local tempo in overlapping windows, retaining the requested
    # metrical level even when an alternate division has higher raw energy.
    at = np.arange(a, b, 2.0)
    bpm = 60 / unit
    bpms = np.arange(round(0.73 * bpm), round(1.35 * bpm) + 1)
    local = []
    for t in at:
        x = env[max(0, round((t - 4.0) / dt)) : round((t + 4.0) / dt)]
        if len(x) < 100:
            local.append(bpm)
            continue
        weight = _scores(x, dt, bpms) - 0.65 * np.abs(np.log(bpms / bpm))
        local.append(bpms[weight.argmax()] if weight.max() > 0.045 else bpm)
    rate = ndimage.median_filter(local, size=3, mode="nearest")
    rate = np.where(abs(rate / bpm - 1) < 0.035, bpm, rate)
    # Suppress extra metrical beats inside fermatas with genuine quiet gaps.
    gaps = np.flatnonzero(np.diff(np.r_[1, mask.astype(int), 1])).reshape(-1, 2) * dt
    gaps = gaps[(gaps[:, 0] > a) & (gaps[:, 1] < b) & (gaps[:, 1] - gaps[:, 0] > 2.75 * unit)]
    clock = np.unique(np.r_[at, b, gaps.ravel()])
    centers = (clock[1:] + clock[:-1]) / 2
    freq = np.interp(centers, at, rate) / 60
    for left, right in gaps:
        i, j = np.searchsorted(clock, [left, right])
        freq[i:j] = 1 / (right - left)
    return clock, np.r_[0, np.cumsum(freq * np.diff(clock))]


def _snap(grid, features):
    """Jointly score observed attacks and unsnapped beats, preserving both endpoints."""
    _, _, times, strengths, _ = features
    if not len(times):
        return grid
    # Preserve a stable pulse when repeated near-beat onsets are consistently
    # close. The peak of a bowed attack need not coincide with its written beat.
    pos = np.searchsorted(times, grid)
    distances = np.minimum(
        abs(grid - times[np.maximum(0, pos - 1)]), abs(grid - times[np.minimum(pos, len(times) - 1)])
    )
    if len(grid) > 3 and np.mean(distances[:-1] < np.diff(grid) * 0.06) > 0.75:
        return grid
    trace = []
    candidates = []
    last = score = np.array([0.0])
    for i, t in enumerate(grid):
        unit = min(
            grid[max(i, 1)] - grid[max(i, 1) - 1],
            grid[min(i + 1, len(grid) - 1)] - grid[min(i, len(grid) - 2)],
        )
        radius = 0.36 * unit
        lo, hi = np.searchsorted(times, [t - radius, t + radius])
        if i in (0, len(grid) - 1):
            lo = hi = 0
        offsets = np.r_[0.0, times[lo:hi] - t]
        rewards = np.r_[0.0, strengths[lo:hi]] - 3 * (offsets / unit) ** 2
        values = score[None, :] - 5 * ((offsets[:, None] - last[None, :]) / unit) ** 2
        trace.append(values.argmax(axis=1))
        candidates.append(t + offsets)
        score = values.max(axis=1) + rewards
        last = offsets
    k = 0
    for i in reversed(range(len(grid))):
        grid[i] = candidates[i][k]
        k = trace[i][k]
    return grid


def _result(grid, beats):
    boundaries = grid[::beats]
    fractions = (grid[:-1].reshape(-1, beats) - boundaries[:-1, None]) / np.diff(boundaries)[:, None]
    pulses = []
    for row in fractions:
        # A very long fermata may exceed the editor's pulse constraints.
        pulses.append(row[1:].tolist() if min(np.diff(np.r_[row, 1])) > 0.02 else [])
    return boundaries.tolist(), pulses


def align(y, sr, starts, beats):
    """Fit supplied bars while preserving their count and endpoint times."""
    n = len(starts) - 1
    features = _features(y, sr)
    grid = np.interp(np.arange(n * beats + 1) / beats, np.arange(n + 1), starts)
    if len(features[2]) and np.allclose(np.diff(starts), starts[1] - starts[0]):
        times, clock = _clock(features, starts[0], starts[-1], (starts[1] - starts[0]) / beats)
        if abs(clock[-1] / (n * beats) - 1) < 0.15:
            grid = np.interp(np.linspace(0, clock[-1], n * beats + 1), clock, times)
    return _result(_snap(grid, features), beats)


def fit_recording(y, sr, bpm, meter, first=None, later=None):
    """Fit an audio-only score. A later anchor is (one-based bar start, seconds)."""
    if meter not in ("2/4", "3/4", "4/4", "6/8") or not 25 <= bpm <= 240:
        raise ValueError("Choose a supported meter and a tempo from 25 to 240.")
    beats = int(meter[0])
    unit = 60 / bpm * 4 / int(meter[-1])
    features = _features(y, sr)
    active = np.flatnonzero(features[-1])
    duration = len(y) / sr
    if first is None:
        first = 0.0
        if len(active) and active[0] * features[1] > 0.35 * unit:
            first = float(active[0] * features[1])
    if not 0 <= first <= duration - 0.1:
        raise ValueError("Place the first beat within the recording.")
    segments = []
    if later is not None:
        bar, time = later
        if (
            type(bar) is not int
            or not 2 <= bar <= 4001
            or not first < time <= duration
            or time - first < 0.101 * (bar - 1)
        ):
            raise ValueError("Place a later bar after the first beat within the recording.")
        segments.append((first, time, bar - 1))
        first = time
    if first < duration:
        segments.append((first, duration, None))
    grid = []
    for a, b, count in segments:
        times, clock = _clock(features, a, b, unit)
        if count is None:
            count = max(1, math.ceil((clock[-1] - 0.15) / beats))
        if len(grid) + count * beats > 4000 * beats:
            raise ValueError("Score exceeds 4,000 bars. Split the recording into sections.")
        # A partial final bar should not redistribute the last few beats
        # across the entire recording.
        if b == duration and (later is None or b != later[1]) and count > 1:
            prior = (count - 1) * beats
            position = np.r_[np.arange(prior), np.linspace(prior, clock[-1], beats + 1)]
        else:
            position = np.linspace(0, clock[-1], count * beats + 1)
        targets = np.interp(position, clock, times)
        _snap(targets, features)
        if np.min(np.diff(targets[::beats])) < 0.101:
            raise ValueError("Too little recording time between anchors.")
        grid.extend(targets[:-1])
    return _result(np.asarray([*grid, duration]), beats)


def edges_for(starts, pulses, steps):
    values = []
    for a, b, f in zip(starts, starts[1:], pulses):
        anchors = [0, *f, 1]
        values.extend(
            a + (b - a) * np.interp(np.arange(steps) / steps, np.linspace(0, 1, len(anchors)), anchors)
        )
    return np.array([*values, starts[-1]])
