"""Local note-conditioned instrument activity. One violin color can support several desks."""

import os
from functools import lru_cache
from pathlib import Path

import numpy as np
from scipy.special import softmax

CLASSES = "fl ob cl bn hn tp tb tuba timp hp vn1 va vc db".split()
WEIGHTS = Path(__file__).with_name("instrument-v1.npz")


@lru_cache(maxsize=2)
def weights(path):
    with np.load(path, allow_pickle=False) as data:
        if int(data["schema"]) != 1 or list(data["classes"]) != CLASSES:
            raise ValueError("Incompatible Scora instrument model.")
        return [data[k] for k in ("mean", "scale", "w", "b", "v", "c")]


def infer(x, params):
    mean, scale, w, b, v, c = params
    hidden = np.tanh(np.clip((x - mean) / scale, -6, 6) @ w + b)
    return softmax((hidden @ v + c) / 1.35, axis=1)


def activity(hits, y, tuning):
    """Combine the individual attack with a soft, two-sided estimate of local activity."""
    if not hits:
        return {}
    from .timbre import features

    x = np.stack([features(y, h, tuning) for h in hits])
    params = weights(Path(os.environ.get("SCORA_INSTRUMENT_MODEL", WEIGHTS)))
    p = infer(x, params)
    if not np.isfinite(p).all():
        raise ValueError("Invalid instrument model output.")
    start = np.asarray([h.start for h in hits])
    # Pool observations by half-second, accounting for note durations. Allow fresh entries.
    frames = np.zeros((int(max(h.end for h in hits) * 2) + 2, len(CLASSES)))
    for h, row in zip(hits, p):
        region = frames[int(2 * h.start) : int(2 * h.end) + 1]
        np.maximum(region, row * h.confidence, out=region)
    from scipy.ndimage import gaussian_filter1d

    local = gaussian_filter1d(frames, 1.5, axis=0)[(start * 2).astype(int)]
    post = p * (0.65 + local)
    post /= post.sum(axis=1, keepdims=True)
    return {id(h): dict(zip(CLASSES, row, strict=True)) for h, row in zip(hits, post)}


def support(prob, track):
    from .profiles import INSTRUMENTS

    label = next((k for k in CLASSES if INSTRUMENTS[k].program == track.program), None)
    return float(prob.get(label, 0.0))
