"""Singing activity, separated-source agreement and instrument-independent panning."""

import numpy as np
from scipy import fft


def soprano(inst, voice, evidence=None):
    """Trace one line through the phrase. Silence competes with every candidate.

    A quiet separated stem can reflect a separator dropout. Only bridge this
    from the ensemble when enough distinct simultaneous parts remain audible.
    """
    states = np.r_[0, 48:93]
    path = []
    last = np.zeros(len(states))
    jump = np.minimum(abs(states[:, None] - states), 12)
    trans = 0.018 * jump + 0.045 * (jump > 0)
    trans[0, :] = trans[:, 0] = 0.115
    trans[0, 0] = 0
    for i, row in enumerate(inst):
        n = states[1:]
        mix = row[n - 21]
        if evidence is not None:
            mix = 0.8 * mix + 0.32 * np.sqrt(np.minimum(1, 1.65 * evidence[i, n - 21])) * (mix > 0.045)
        # The same upper pitch in a clean residual may be a doubling.
        salience = mix + 0.014 * (n - 60)
        salience[(n < 57) | (mix < 0.195)] = -1
        if voice is not None:
            vocal = voice[i, n - 21]
            scores = vocal - 0.21 - 0.16 * np.maximum(0, mix - 0.25) - 0.02 * np.maximum(0, 60 - n)
            scores[vocal < 0.16] = -1
            if max(vocal) < 0.27 and np.count_nonzero(mix[n >= 55] > 0.24) >= 3 and max(vocal) > 0.08:
                scores = np.maximum(scores, salience - 0.55)
        else:
            scores = salience - 0.24
        cost = last[:, None] - trans
        path.append(cost.argmax(axis=0))
        last = cost.max(axis=0) + np.r_[0.0, scores]
    k = last.argmax()
    result = []
    for previous in reversed(path):
        result.append(int(states[k]) or None)
        k = previous[k]
    return result[::-1]


def panorama(stereo, sr, edges, tuning):
    """Energy pan at the fundamental and the first two upper partials."""
    if stereo is None:
        return None
    size = 4096
    win = np.hanning(size).astype(np.float32)
    freqs = tuning * 2 ** ((np.arange(21, 109) - 69) / 12)
    bins = (freqs[:, None] * np.arange(1, 4) * size / sr).round().astype(int).clip(0, size // 2)
    valid = freqs[:, None] * np.arange(1, 4) < sr / 2
    pan = np.zeros((len(edges) - 1, 88), np.float32)
    for i in range(0, len(pan), 96):
        t = pan[i : i + 96]
        center = (edges[i : i + len(t)] + edges[i + 1 : i + 1 + len(t)]) * sr / 2
        idx = (center[:, None].astype(int) + np.arange(size) - size // 2).clip(0, len(stereo) - 1)
        x = stereo[idx].astype(np.float32)
        mag = abs(fft.rfft(x * win[None, :, None], axis=1))[:, bins, :]
        a = (mag * valid[None, :, :, None] / np.arange(1, 4)[None, None, :, None]).sum(axis=2)
        t[:] = (a[:, :, 1] - a[:, :, 0]) / np.maximum(a.sum(axis=-1), 1e-6)
    return pan
