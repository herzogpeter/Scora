"""Test model splits against the local amplitude envelope of a sung pitch."""

from dataclasses import replace

import numpy as np

from .audio import SR


def attack(y, when, hz):
    # Use local complex projections, so a concurrent attack elsewhere doesn't
    # automatically split every sustained vowel in the mix.
    width = round(SR * np.clip(5 / hz, 0.025, 0.060))
    centers = np.arange(-0.075, 0.076, 0.0075) + when
    k = np.arange(width)
    positions = np.round(centers * SR).astype(int)[:, None] + k - width // 2
    if positions.min() < 0 or positions.max() >= len(y):
        return True
    kernel = np.hanning(width) * np.exp(2j * np.pi * k * hz / SR)
    energy = np.abs(y[positions] @ kernel)
    before, after = np.median(energy[:4]), np.median(energy[-4:])
    # Weak or severely masked evidence should stay available for review.
    if min(before, after) < 0.0001 * width:
        return True
    dip = min(energy[4:-4]) < 0.57 * min(before, after)
    return dip or after > 1.9 * before


def smooth(hits, y, tuning):
    active = {}
    out = []
    for h in sorted(hits, key=lambda n: n.start):
        previous = active.get(h.pitch)
        if (
            previous
            and abs(h.start - previous.end) < 0.014
            and not attack(y, h.start, tuning * 2 ** ((h.pitch - 69) / 12))
        ):
            previous.end = h.end
            previous.confidence = min(previous.confidence, h.confidence)
        else:
            active[h.pitch] = replace(h)
            out.append(active[h.pitch])
    return out
