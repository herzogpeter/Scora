"""Run optional local section decoding, using only the original mix and its detections."""

import numpy as np

from . import audio, families, fusion


def process(y, stereo, tuning, progress, parts, full, mode, folder, instrument_model):
    from .recognition import recognize

    progress(77, "Estimating orchestral sections")
    sections = families.separate(y, stereo, full, parts, tuning)
    if folder:
        for name, signal in sections.items():
            audio.save_wav(folder / f"section-{name}.wav", signal)
    if mode == "listen":
        return full
    sections.pop("residual", None)
    decoded = []
    for i, (name, signal) in enumerate(sections.items()):
        if np.max(np.abs(signal)) < 1e-5:
            continue
        roster = [t for t in parts if families.family(t) == name]

        def update(p, message, index=i, label=name):
            progress(78 + 11 * (index + p / 77) / len(sections), f"{label.title()} · {message}")

        decoded.extend(
            recognize(signal, "orchestra", tuning, update, None, False, None, roster, instrument_model)
        )
    if mode == "sections":
        return decoded
    progress(89, "Checking section estimates against the recording")
    return fusion.reconcile(full, decoded, y, tuning, parts)
