"""Recordings and notation share one piecewise-linear clock with hard anchors."""

import math

import numpy as np

from . import alignment
from .audio import SR
from .ensemble import Measure


def estimate_tuning(y) -> float:
    """Estimate deviation modulo one semitone, expressed as A4 nearest 440 Hz.

    Historical tuning a semitone away is ambiguous without a score. A thin or
    diffuse spectrum falls back to concert pitch. Sample at most 96 windows.
    """
    width = min(len(y), 8192)
    if width < 2048:
        return 440.0
    win = np.hanning(width)
    clock = np.linspace(0, len(y) - width, min(96, len(y) // width + 1), dtype=int)
    direction = 0j
    weight = 0.0
    for start in clock:
        frame = np.asarray(y[start : start + width])
        if frame.ndim == 2:
            frame = frame.mean(axis=1)
        nfft = 16384
        mag = abs(np.fft.rfft(win * frame, n=nfft))
        peak = mag.max()
        if not np.isfinite(peak) or peak < 1e-3 or peak < 8 * np.median(mag):
            continue
        indices = (
            np.flatnonzero((mag[1:-1] > mag[:-2]) & (mag[1:-1] > mag[2:]) & (mag[1:-1] > peak * 0.18))
            + 1
        )
        selected = indices[(indices > 65 * nfft / SR) & (indices < 1800 * nfft / SR)]
        if not len(selected):
            continue
        left, center, right = [np.log(mag[selected + delta] + 1e-12) for delta in (-1, 0, 1)]
        fine = selected + 0.5 * (left - right) / (left + right - 2 * center)
        phase = 12 * np.log2(fine * SR / nfft / 440)
        # The circular mean avoids cancellations near a pitch-class boundary.
        importance = mag[selected] ** 2
        direction += np.sum(importance * np.exp(2j * np.pi * phase))
        weight += float(importance.sum())
    if weight == 0 or abs(direction) / weight < 0.45:
        return 440.0
    return round(440 * 2 ** (float(np.angle(direction)) / (24 * np.pi)), 1)


def _pulse_score(times, strengths, start, stop, interval):
    """Reward a regularly occupied grid without disallowing extra subdivisions."""
    if not len(times):
        return 0.0
    beats = np.arange(start, stop - interval * 0.25, interval)
    if len(beats) < 3:
        return 0.0
    ix = np.searchsorted(times, beats)

    def proximity(j):
        j = np.clip(j, 0, len(times) - 1)
        skew = np.abs(times[j] - beats) / interval
        return np.exp(-0.5 * (skew / 0.105) ** 2) * (0.72 + 0.28 * strengths[j])

    return float(np.maximum(proximity(ix), proximity(ix - 1)).mean())


def _lattice(env, dt, times, start, stop, period):
    """Estimate subdivision support among salient attacks, across a range of tempi."""
    active = times[(times >= start) & (times < stop)]
    if len(active) < 3:
        return 0.0
    flux = env[np.rint(active / dt).astype(int).clip(0, len(env) - 1)]
    peak = np.argsort(-flux)[: max(4, round(stop - start))]
    phase = (active[peak] - start) / period
    w = flux[peak] ** 0.5
    w /= max(w.sum(), 1e-9)

    def support(n):
        err = np.abs(phase * n - np.rint(phase * n)) / n
        return np.dot(w, np.exp(-0.5 * (err / min(0.04, 0.14 / n)) ** 2))

    return max(support(2), support(3), support(4))


def _tempo(y, first, template, later):
    if later is not None:
        count, end = later
        rate = 60 * template.quarters * (count - 1) / (end - first)
        if not 10 <= rate <= 500:
            raise ValueError("The second anchor implies an unsupported tempo.")
        return round(rate, 5)
    # Rank independent beat and half/double interpretations. Use quarter notes
    # for the tempo even when the written denominator differs.
    clip = y[round(first * SR) :]
    choices = alignment.tempo_candidates(clip, SR)
    if len(choices) == 1:
        return choices[0]
    env, dt, times, strengths, _ = alignment._features(clip[: SR * 24], SR)
    # Consider additional subdivisions where strong syncopation hides the
    # primary pulse in autocorrelation. Only promote an alternative with
    # strong alignment and a clear place for the first downbeat.
    candidates = np.arange(25, 241)
    period = np.asarray([_lattice(env, dt, times, 0, len(env) * dt, 60 / b) for b in candidates])
    weights = np.exp(-0.4 * np.log2(candidates / 105) ** 2)
    if period.max() > 0.68:
        for j in np.argsort(-period * weights)[:3]:
            if candidates[j] not in choices:
                choices.append(int(candidates[j]))
    score = alignment._scores(env, dt, np.asarray(choices))
    prior = np.exp(-0.4 * np.log2(np.asarray(choices) / 105) ** 2)
    coverage = [_pulse_score(times, strengths, 0, len(env) * dt, 60 / c) for c in choices]
    evidence = np.maximum(0, period[np.asarray(choices) - 25] - 0.42)
    return choices[int(np.argmax((score + 0.23 * np.asarray(coverage) + evidence) * prior))]


def _segment(features, a, b, beats, unit, forced, align):
    """Do not let a fraction of a beat in a reverb tail create an extra bar."""
    span = b - a
    if forced is not None:
        unit = span / (beats * forced)
    normal = span / (beats * unit)
    count = forced or max(1, math.ceil(normal - 1e-6))
    if count > 4000:
        raise ValueError("At most 4,000 bars are supported.")
    if not align:
        return np.linspace(a, b if forced else a + count * beats * unit, count + 1).tolist(), [
            [] for _ in range(count)
        ]

    env, dt, times, strengths, _ = features
    rounded = max(1, round(normal))
    near_end = abs(normal - rounded) * beats <= 0.24
    if near_end and forced is None:
        count = rounded
    base = np.arange(count * beats + 1) * unit + a
    if forced:
        base[-1] = b
    # In a steady take, do not follow a sustained note's attack peak,
    # harmonics or syncopated subdivisions away from the regular clock.
    valid = times[(times >= a) & (times < b)]
    steady = (
        _lattice(env, dt, times, a, b, unit) >= 0.65
        or _pulse_score(times, strengths, a, b, unit) >= 0.79
    )
    if steady or len(valid) < 3:
        if near_end or forced:
            base[-1] = b
        else:
            base[-beats - 1 :] = np.linspace(base[-beats - 1], b, beats + 1)
        return alignment._result(base, beats)

    seconds, ticks = alignment._clock(features, a, b, unit)
    if not forced:
        count = max(1, math.ceil((ticks[-1] - 0.24) / beats))
        if count > 4000:
            raise ValueError("At most 4,000 bars are supported.")
    if forced or count == 1 or abs(count * beats - ticks[-1]) < 0.25:
        target = np.linspace(0, ticks[-1], count * beats + 1)
    else:
        last = (count - 1) * beats
        target = np.r_[np.arange(last), np.linspace(last, ticks[-1], beats + 1)]
    grid = alignment._snap(np.interp(target, ticks, seconds), features)
    return alignment._result(grid, beats)


def fit(
    y,
    template: Measure,
    bpm_auto: bool,
    first: float,
    align: bool,
    later: tuple[int, float] | None = None,
) -> list[Measure]:
    """Fit bar starts and denominator pulses, preserving supplied anchor times."""
    end = len(y) / SR
    if not 0 <= first <= end - 0.1:
        raise ValueError("Place the first beat within the recording.")
    regions = []
    start = first
    if later is not None:
        bar, t = later
        if (
            type(bar) is not int
            or not 2 <= bar <= 4001
            or not first < t <= end
            or t - first < 0.1 * (bar - 1)
        ):
            raise ValueError("Place the second anchor after the first and within the recording.")
        regions.append((first, t, bar - 1))
        start = t
    if start < end:
        regions.append((start, end, None))
    bpm = _tempo(y, first, template, later) if bpm_auto else template.bpm
    beats = int(template.meter.split("/")[0])
    unit = template.quarters * 60 / bpm / beats
    features = alignment._features(y, SR) if align else None
    bars = []
    for a, b, n in regions:
        edges, pulses = _segment(features, a, b, beats, unit, n, align)
        if len(bars) + len(pulses) > 4000 or min(np.diff(edges)) <= 0:
            raise ValueError("Check the tempo and meter. At most 4,000 bars are supported.")
        for x, z, f in zip(edges[:-1], edges[1:], pulses, strict=True):
            bars.append(template.model_copy(deep=True, update=dict(start=x, end=z, bpm=bpm, pulses=f)))
    return bars
