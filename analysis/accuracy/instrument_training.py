"""Isolated timbre calibration signals for the local orchestral classifier.

These analytic approximations are training data, never performance references.
Only one target is labeled. Other partials, room reflections and broadband noise
deliberately obscure its spectrum. No recordings or sampled instruments needed.
"""

import numpy as np

from server.performance import Hit
from server.profiles import INSTRUMENTS

SR = 22050
# Approximate middle register, harmonic rolloff, spectral resonance in Hz,
# strength of resonance, even partial gain, attack in ms, vibrato in cents.
# These are synthesis controls, not measured values for a particular player.
COLORS = {
    "fl": (79, 2.15, 1600, 0.18, 1.00, 32, 14),
    "ob": (72, 1.14, 1350, 1.45, 0.75, 24, 11),
    "cl": (66, 1.25, 1750, 0.44, 0.17, 26, 3),
    "bn": (49, 1.09, 520, 1.24, 0.72, 38, 8),
    "hn": (56, 1.21, 890, 0.70, 1.10, 46, 2),
    "tp": (68, 0.74, 1800, 1.24, 1.00, 17, 5),
    "tb": (51, 0.89, 1100, 1.00, 1.04, 29, 4),
    "tuba": (36, 1.00, 465, 0.81, 1.23, 42, 2),
    "timp": (45, 1.55, 190, 0.30, 1.00, 4, 0),
    "hp": (60, 1.46, 520, 0.41, 1.00, 5, 0),
    "vn1": (76, 0.96, 2650, 1.25, 0.98, 36, 23),
    "va": (61, 1.01, 1540, 1.06, 1.00, 40, 19),
    "vc": (49, 1.05, 640, 0.95, 1.03, 45, 17),
    "db": (37, 1.08, 330, 0.97, 1.16, 58, 11),
}
_BOW = {"vn1", "va", "vc", "db"}
_BRASS = {"hn", "tp", "tb", "tuba"}
_WIND = {"fl", "ob", "cl", "bn"}
_T = np.arange(SR, dtype=np.float32) / SR


def _target(rng, part, pitch, count):
    mid, roll, resonance, strength, even, attack, vibrato = COLORS[part]
    plain = rng.random() < 0.28
    plucked = part == "hp" or (part in _BOW and rng.random() < 0.07)
    drum = part == "timp"
    t = _T[:count]
    hz = 440 * 2 ** ((pitch - 69 + rng.normal(0, 0.041)) / 12)
    attack *= rng.uniform(0.48, 1.7) * 0.001
    if plucked:
        attack = rng.uniform(0.0015, 0.009)
    fall = rng.uniform(0.009, 0.086)
    env = np.minimum(1, t / attack) * np.minimum(1, (count / SR - t) / fall)
    if plucked or drum:
        env *= np.exp(-rng.uniform(1.35, 5.5) * t)
    else:
        env *= 1 + rng.uniform(-0.28, 0.32) * t / t[-1]
    phase = t * (2 * np.pi * hz)
    if vibrato and rng.random() > 0.13:
        rate = rng.uniform(4.1, 7.2)
        depth = vibrato * rng.uniform(0.24, 1.55) * np.log(2) / 1200
        phase += depth * hz / rate * np.sin(2 * np.pi * rate * t + rng.uniform(0, 6.28))
    if drum:
        ratios = np.array([1, 1.49, 1.98, 2.45, 2.91, 3.52], dtype=np.float32)
        phase += rng.uniform(0.07, 0.6) * (1 - np.exp(-45 * t))
    else:
        limit = min(int(SR * 0.465 / hz), int(rng.integers(5, 11 if plain else 17)))
        ratios = np.arange(1, limit + 1, dtype=np.float32)
    count_h = len(ratios)
    slope = max(0.35, roll + rng.normal(0, 0.19) - 0.003 * (pitch - mid))
    amps = ratios ** (-slope)
    amps[1::2] *= rng.uniform(0.78, 1.25) * even
    if not plain:
        center = resonance * rng.uniform(0.75, 1.35)
        amps *= 1 + strength * np.exp(-3.7 * np.log(ratios * hz / center) ** 2)
        amps *= rng.lognormal(0, 0.29, count_h)
    if part in _WIND and part != "fl" and rng.random() < 0.22:
        amps[1::2] *= 0.4
    if plucked:
        notch = np.pi * rng.uniform(0.11, 0.37)
        amps *= abs(np.sin(notch * ratios)) / np.sin(notch)
    if drum:
        amps[1] *= rng.uniform(0.7, 1.8)
    angles = rng.uniform(-np.pi, np.pi, count_h).astype(np.float32)
    tones = ratios[:, None] * phase + angles[:, None]
    np.sin(tones, out=tones)
    tones *= amps[:, None]
    if drum or plucked:
        tones[2:] *= np.exp(-rng.uniform(2, 7) * t)
    if part in _BRASS:
        tones[2:] *= np.minimum(1, t / rng.uniform(0.025, 0.113))
    signal = tones.sum(axis=0)
    if not plain:
        # A little breath or bow noise, or a very short noisy impact.
        noise = rng.standard_normal(count, dtype=np.float32)
        if part in _WIND or part in _BOW:
            signal += rng.uniform(0.002, 0.042) * noise
        else:
            signal += rng.uniform(0.02, 0.31) * np.exp(-63 * t) * noise
    return signal * env


def example(rng: np.random.Generator, instrument: str) -> tuple[np.ndarray, Hit]:
    """Return a mono float32 calibration mixture and the target's direct arrival."""
    part = INSTRUMENTS[instrument]
    mid = COLORS[instrument][0]
    if rng.random() < 0.25:
        pitch = int(rng.integers(part.low, part.high + 1))
    else:
        pitch = int(round(rng.triangular(part.low, mid, part.high)))
    start = int(rng.integers(0, SR // 12))
    count = int(rng.integers(SR // 6, 3 * SR // 4))
    stop = start + count
    y = np.zeros(stop + SR // 8, dtype=np.float32)
    y[start:stop] = _target(rng, instrument, pitch, count)

    if rng.random() < 0.52:
        # Concurrent stationary harmonic interference with independent attack.
        for _ in range(int(rng.integers(1, 4))):
            k = int(rng.integers(0, start + count // 2))
            t = _T[: len(y) - k]
            hz = 440 * 2 ** ((rng.uniform(33, 86) - 69) / 12)
            phase = 2 * np.pi * hz * t + rng.uniform(-3, 3)
            y[k:] += (
                rng.uniform(0.08, 0.69)
                * np.minimum(1, 40 * t)
                * (np.sin(phase) + 0.39 * np.sin(2 * phase) + 0.23 * np.sin(3 * phase))
            )
    if rng.random() < 0.78:
        dry = y.copy()
        for _ in range(int(rng.integers(1, 7))):
            delay = int(rng.integers(60, SR // 9))
            y[delay:] += rng.uniform(-0.24, 0.24) * np.exp(-9 * delay / SR) * dry[:-delay]
    y += rng.uniform(0, 0.012) * rng.standard_normal(len(y), dtype=np.float32)
    y *= rng.uniform(0.19, 0.91) / max(float(abs(y).max()), 1e-6)
    return y, Hit(start / SR, stop / SR, pitch, instrument, 1.0)
