"""Local candidate classifier. No network or history of a particular composition."""

from functools import lru_cache
from pathlib import Path

import numpy as np
from scipy.special import expit

WEIGHTS = Path(__file__).with_name("ensemble-v1.npz")
SCHEMA = 1


def features(inst, voice, ons, att, evidence):
    """Sparse candidate table with neural, harmonic, motion and register features."""
    a, b = (np.zeros_like(inst), np.zeros_like(inst)) if voice is None else (voice, att)
    s = np.zeros_like(inst) if evidence is None else evidence
    mask = (
        ((inst > 0.14) | (a > 0.17) | (s > 0.18))
        & (np.arange(88)[None, :] >= 9)
        & (np.arange(88)[None, :] <= 73)
    )
    t, k = np.nonzero(mask)
    strength = np.maximum(inst, a)
    before = np.maximum(t - 1, 0)
    after = np.minimum(t + 1, len(inst) - 1)
    loud = (strength > 0.32).astype(np.float32)
    higher = np.cumsum(loud[:, ::-1], axis=1)[:, ::-1] - loud
    lower = np.cumsum(loud, axis=1) - loud
    cols = [
        (k - 42) / 12,
        abs(k - 42) / 12,
        higher[t, k],
        lower[t, k],
        np.full(len(k), float(voice is not None)),
    ]
    for x in [inst, a, s, ons, b]:
        cols.extend((x[t, k], x[before, k], x[after, k], x.max(axis=1)[t]))
    for j in [-12, -7, 7, 12, 19]:
        idx = k + j
        cols.append(np.where((idx >= 0) & (idx < 88), strength[t, idx.clip(0, 87)], 0))
    return t, k, np.column_stack(cols).astype("float32")


def infer(x, weights):
    mu, scale, w, b, u, c = weights
    return expit(np.tanh(((x - mu) / scale) @ w + b) @ u + c)


@lru_cache(maxsize=1)
def read_weights():
    if not WEIGHTS.is_file():
        return None
    with np.load(WEIGHTS, allow_pickle=False) as src:
        if int(src["schema"]) != SCHEMA:
            raise ValueError("The local ensemble model requires matching features.")
        return [src[k] for k in ("mu", "scale", "w", "b", "u", "c")]


def predict(inst, voice, ons, att, evidence, weights=None):
    if weights is None:
        weights = read_weights()
    if weights is None:
        return None
    t, k, x = features(inst, voice, ons, att, evidence)
    result = np.zeros((*inst.shape, 5), dtype=np.float32)
    result[t, k] = infer(x, weights)
    return result
