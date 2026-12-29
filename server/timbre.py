"""Pitch-conditioned descriptors of a candidate in a full recording.

The network sees only acoustics and pitch. A broad harmonic search accounts
for tuning and expressive variation. Relative energy in neighbouring bands
discounts broadband noise, and taking a temporal median reduces interference
from independent short attacks. Coincident harmonics can remain ambiguous.
"""

from functools import lru_cache

import numpy as np
from scipy.fft import rfft

from .audio import SR
from .performance import Hit

N_FEATURES = 64
_PARTIAL = np.arange(1, 17)
_MODES = np.array([0.5, 1.5, 2.5, 3.5])
_FRACTIONS = np.linspace(0, 1, 6)
_SCAN = np.linspace(-1, 1, 9)


@lru_cache(maxsize=128)
def _window(n):
    return np.hanning(n).astype(np.float32)


def _spectra(x, starts, width, size):
    frames = np.stack([x[i : i + width] for i in starts])
    return abs(rfft(frames * _window(width), n=size, axis=1))


def features(y: np.ndarray, h: Hit, tuning: float = 440.0) -> np.ndarray:
    """Return 64 gain-independent values for a mono 22.05 kHz candidate."""
    out = np.zeros(N_FEATURES, np.float32)
    a = max(0, round(h.start * SR))
    b = min(len(y), round(h.end * SR))
    if b - a < 32:
        return out
    # Limit the working set even on very long sustains. Keep the true release.
    x = np.asarray(y[a:b], dtype=np.float32)
    width = min(3072, b - a)
    starts = np.rint(_FRACTIONS * (min(b - a, SR) - width)).astype(int)
    starts[-1] = b - a - width
    mag = _spectra(x, starts, width, 4096)
    level = mag.max()
    if not np.isfinite(level) or level <= 1e-15:
        return out
    mag /= level
    pitch = h.pitch + h.cents / 100
    root = tuning * 2 ** ((pitch - 69) / 12) * 4096 / SR
    if not 0 < root < mag.shape[1] - 1:
        return out
    centers = _PARTIAL * root
    visible = centers < mag.shape[1] - 1
    radius = np.minimum(root * 0.22, np.maximum(1, centers * 0.021))
    bins = np.rint(centers[:, None] + radius[:, None] * _SCAN).astype(int)
    bins = bins.clip(1, mag.shape[1] - 2)
    sampled = mag[:, bins]
    peaks = sampled.max(axis=2) * visible
    flank = np.minimum(root * 0.41, radius + 1.8 * 4096 / width)
    side = np.rint(centers[:, None] + flank[:, None] * [-1, 1]).astype(int)
    floor = mag[:, side.clip(1, mag.shape[1] - 1)].mean(axis=2)
    clean = np.maximum(peaks - 0.75 * floor, 0)
    profile = np.median(clean, axis=0)
    total = profile.sum() + 1e-6
    # 0:16 sustained spectral envelope. 16:28 peak-to-floor salience.
    out[:16] = np.log1p(64 * profile / total)
    out[16:28] = np.mean((peaks / (peaks + floor + 0.01))[:, :12], axis=0)
    # 28:36 attack versus sustain. 36:42 envelopes over the note.
    onset = clean[0, :8]
    tail = clean[-2:, :8].mean(axis=0)
    out[28:36] = (onset - tail) / (onset + tail + 0.03)
    energy = clean[:, :5].sum(axis=1)
    out[36:42] = energy / (energy.max() + 1e-6)

    # A short window resolves onset slopes even for brief notes. Keep four
    # landmarks across the first 120 ms, measured at the fundamental.
    n = min(672, (b - a) // 3)
    starts = np.rint(np.linspace(0, min(b - a - n, round(0.12 * SR)), 4)).astype(int)
    short = _spectra(x, starts, n, 1024)
    center = max(1, round(root / 4))
    attack = short[:, max(1, center - 1) : center + 2].max(axis=1)
    out[42:46] = attack / (attack.max() + 1e-16)
    modes = np.rint(root * _MODES).astype(int)
    out[46:50] = mag[:, modes.clip(1, mag.shape[1] - 1)].mean(axis=0) * (modes < mag.shape[1])

    # Estimate pitch movement from the strongest partials using parabolic
    # interpolation. Sub-bin shifts matter at low frequencies.
    idx = np.take_along_axis(bins[None, :, :], sampled.argmax(axis=2)[:, :, None], axis=2)[:, :, 0]
    rows = np.arange(len(idx))[:, None]
    left, mid, right = (mag[rows, idx + d] for d in (-1, 0, 1))
    refined = idx + ((right - left) / (2 * np.maximum(1e-6, 2 * mid - left - right))).clip(-0.5, 0.5)
    error = ((refined / centers - 1) * 50).clip(-1, 1)
    weights = clean**2
    drift = (error * weights).sum(axis=1) / (weights.sum(axis=1) + 1e-7)
    flux = np.abs(np.diff(clean, axis=0)).sum(axis=1)
    out[50:] = [
        (pitch - 60) / 36,
        min((b - a) / SR, 2),
        peaks[:, 0].mean(),
        profile[1::2].sum() / total,
        profile[4:].sum() / total,
        (_PARTIAL @ profile) / total / 16,
        ((centers < 600 * 4096 / SR) @ profile) / total,
        profile.max() / total,
        np.mean(floor * visible) / (np.mean(peaks) + 0.01),
        np.mean(flux) / (clean.sum(axis=1).max() + 1e-6),
        drift.mean(),
        drift.std(),
        np.abs(np.diff(drift)).mean(),
        np.sum(weights * np.abs(error - drift[:, None])) / (weights.sum() + 1e-6),
    ]
    return out
