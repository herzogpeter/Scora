"""Test a second timbre source in one stereo mix. No samples or part audio are published."""

import hashlib
import json
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np

from server.profiles import tracks
from server.recognition import decode

from .genre_bench import compare_events, written_events
from .genre_cases import CLOCK, PROBES, SR, _checksum, fixture

PROGRAM = Path(__file__).with_name("calibration.swift")
BANK = Path("/System/Library/Components/CoreAudio.component/Contents/Resources/gs_instruments.dls")


def build():
    """Build once with the local bank, then retain only the composite for repeatable runs."""
    probe = PROBES["orchestra"]
    y, ref = fixture(probe)
    parts = tracks("orchestra")
    assert tuple(p.id for p in parts) == probe.staves
    requests = [[parts[i].program, pitch, round(d * SR / 2)] for _, _, pitch, i, d in ref]
    cache = Path(".data/mixes")
    cache.mkdir(parents=True, exist_ok=True)
    signature = hashlib.sha256(
        PROGRAM.read_bytes() + BANK.read_bytes() + json.dumps([ref, requests]).encode()
    ).hexdigest()
    path = cache / (signature + ".npy")
    if path.exists():
        return np.load(path, allow_pickle=False), ref
    mix = np.zeros((len(y), 2), np.float64)
    with TemporaryDirectory() as tmp:
        exe = str(Path(tmp) / "render")
        subprocess.run(["swiftc", "-suppress-warnings", str(PROGRAM), "-o", exe], check=True)
        subprocess.run([exe, tmp], input=json.dumps(requests).encode(), check=True, timeout=90)
        for k, (bar, start, _, part, _) in enumerate(ref):
            samples = np.fromfile(Path(tmp) / f"{k}.f32", dtype="<f4").astype(float)
            if len(samples) != requests[k][2] or np.max(abs(samples)) < 1e-6:
                raise ValueError("Check offline sampler output.")
            samples[-256:] *= np.linspace(1, 0, 256)
            samples /= np.sqrt(np.mean(samples**2))
            a = round((4 * bar + start) * SR / 2)
            pan = 0.23 + 0.54 * ((7 * part + 3) % 15) / 14
            mix[a : a + len(samples)] += samples[:, None] * np.sqrt([1 - pan, pan])
    result = (mix * (0.82 / np.max(abs(mix)))).astype("<f4")
    np.save(path, result, allow_pickle=False)
    return result, ref


def run():
    x, ref = build()
    score = decode(x.mean(axis=1), "orchestra", stereo=x, **CLOCK)
    return dict(
        scope="macOS General MIDI isolated tone renderings, combined into one stereo signal. Known grid.",
        input_sha256=_checksum(x),
        sample_rate=SR,
        clock=CLOCK,
        **compare_events(ref, written_events(score)),
    )
