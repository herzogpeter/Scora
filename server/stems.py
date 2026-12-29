"""Four-stem overlap-add with the same pinned ONNX model as the aria path."""

import numpy as np
from scipy.signal import resample_poly

from . import audio

NAMES = ("drums", "bass", "other", "vocals")


def isolate(y, stereo, progress):
    model = audio.onnx(audio.MODEL)
    width, overlap = 171990, 11025
    buffer = np.zeros((4, len(y)), dtype=np.float32)
    fade = np.linspace(0, 1, overlap, dtype=np.float32)
    for a in range(0, len(y), width - overlap):
        progress(8 + int(37 * a / len(y)), "Separating drums, bass, other and vocals")
        z = min(a + width, len(y))
        mix = stereo[a:z] if stereo is not None else np.repeat(y[a:z, None], 2, axis=1)
        x = resample_poly(mix, 2, 1, axis=0)
        block = np.pad(x.T, ((0, 0), (0, 2 * width - len(x))))
        all_stems = model.run(["stems"], {"mix": block[None].astype("float32")})[0][0]
        out = resample_poly(all_stems.mean(axis=1), 1, 2, axis=1)[:, : z - a]
        if a:
            out[:, :overlap] *= fade
            buffer[:, a : a + overlap] *= 1 - fade
        buffer[:, a:z] += out
        if z == len(y):
            break
    return dict(zip(NAMES, buffer))
