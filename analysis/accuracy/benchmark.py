"""Read-only diagnosis on Scora's shipped synthetic study. Run as a module from repo root."""

import argparse
import hashlib
import json
import math
from collections import Counter
from importlib.metadata import version

import numpy as np
from scipy import signal
from scipy.io import wavfile

from server import audio
from server.alignment import align
from server.music import PARTS, midi, offsets
from server.study import study


def events(bars):
    for i, bar in enumerate(bars):
        for v, part in enumerate(bar.parts):
            for tick, note in offsets(part):
                if note.p != "R":
                    yield (i, tick, midi(note.p), v, note.d), note.confidence


def compare(reference, predictions):
    """Multiset intersection. A single detected note cannot cover two unison parts."""
    expected, actual = Counter(reference), Counter(predictions)
    r, p = expected.total(), actual.total()
    tp = (expected & actual).total()
    return dict(
        matched=tp,
        reference=r,
        estimated=p,
        precision=tp / p if p else None,
        recall=tp / r if r else None,
        f1=2 * tp / (r + p) if r + p else None,
    )


def metrics(reference, predicted):
    ref = [e for e, _ in events(reference)]
    output = list(events(predicted))
    est = [e for e, _ in output]

    def frames(seq):
        return ((i, t + j, p, v) for i, t, p, v, d in seq for j in range(d))

    def staff(seq, v):
        return [k for k in seq if k[3] == v]

    def prefix(a, b, length):
        return compare([x[:length] for x in a], [x[:length] for x in b])

    by_staff = {}
    for v, name in enumerate(PARTS):
        a, b = staff(ref, v), staff(est, v)
        by_staff[name] = dict(onset=prefix(a, b, 4), exact=compare(a, b))
    return dict(
        sounding_slots=compare(frames(ref), frames(est)),
        onset_without_part=prefix(ref, est, 3),
        onset_with_part=prefix(ref, est, 4),
        exact=compare(ref, est),
        macro_f1=sum(row["exact"]["f1"] for row in by_staff.values()) / len(PARTS),
        by_staff=by_staff,
        confidence_bins={
            label: compare(ref, [k for k, c in output if c is not None and (c < 0.65) == low])
            for label, low in (("below_65", True), ("at_least_65", False))
        },
    )


def run(skip_separation=False):
    p = study()
    path = audio.ROOT / ".data/study/audio.wav"
    if not path.is_file():
        path = audio.DATA / "study/audio.wav"
    sr, pcm = wavfile.read(path)
    assert sr == audio.SR and pcm.shape == (round(p.duration * sr),) and pcm.dtype == np.int16
    y = pcm.astype("float32") / 32768
    bpm = audio.estimate_bpm(y)
    n = math.ceil(len(y) / sr * bpm / (p.ticks * 15) - 1e-6)
    fitted, pulses = align(y, sr, np.arange(n + 1) * p.ticks * 15 / bpm, int(p.meter[0]))
    out = dict(
        scope="Synthetic 24-bar study only. Four written parts. No keyboard target.",
        input_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
        versions={lib: version(lib) for lib in ("numpy", "scipy", "onnxruntime", "basic-pitch")},
        reference_bpm=p.bpm,
        detected_bpm=bpm,
        fitted_bars=n,
        runs=[],
    )

    def noop(*args):
        pass

    for split in [False] if skip_separation else [False, True]:
        ensemble = y
        voice = None
        if split:
            stereo = np.repeat(signal.resample_poly(y, 2, 1)[:, None], 2, axis=1)
            vocals = audio.separate(stereo, noop)
            voice = audio.predict(vocals, p.tuning, noop, 0, 1)
            ensemble = y - vocals
        inst = audio.predict(ensemble, p.tuning, noop, 0, 1)
        for timing, starts, pulse in (("known", p.starts, None), ("detected", fitted, pulses)):
            for step in (2, 1):
                bars = audio.quantize(
                    inst,
                    voice,
                    len(starts) - 1,
                    p.ticks,
                    15 / (p.bpm if timing == "known" else bpm),
                    step,
                    p.key,
                    starts=starts,
                    pulses=pulse,
                    audio=ensemble,
                    tuning=p.tuning,
                )
                out["runs"].append(
                    dict(demucs=split, timing=timing, grid=16 // step, **metrics(p.bars, bars))
                )
    return out


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--skip-separation", action="store_true")
    print(json.dumps(run(parser.parse_args().skip_separation), indent=2))
