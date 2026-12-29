"""Convert verified local training performances into aligned supervision.

Use the frozen corpus checks to detect split leakage before decoding any WAV.
Neither predictions nor dev/test labels participate in model examples.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import numpy as np
from scipy import signal
from scipy.io import wavfile

from server import audio
from server.alignment import edges_for
from server.music import Project, midi, offsets

from . import corpus


def _training(path: Path):
    manifest, fingerprint, references = corpus.load(path, split="train")
    if not references:
        raise ValueError("No verified train performances in this manifest.")
    lock = path.with_suffix(".lock")
    if not lock.is_file() or lock.read_text().strip() != fingerprint:
        raise ValueError("Training requires a frozen manifest. Inputs changed or lock missing.")
    return [(r, references[r.recording]) for r in manifest.performances if r.split == "train"]


def train_fingerprint(manifest_path: Path) -> str:
    """Identify exactly the ordered training examples, independent of test IDs and outputs."""
    path = Path(manifest_path)
    rows = [
        [
            r.work,
            r.recording,
            corpus.digest(path.parent / r.audio),
            corpus.digest(path.parent / r.reference),
        ]
        for r, _ in _training(path)
    ]
    return hashlib.sha256(json.dumps(rows, separators=(",", ":")).encode()).hexdigest()


def _labels(p: Project):
    targets = np.zeros((p.ticks * len(p.bars), 4), dtype=np.int16)
    attacks = np.zeros_like(targets)
    pending = [None] * 4
    for i, b in enumerate(p.bars):
        for staff, notes in enumerate(b.parts):
            for tick, n in offsets(notes):
                a = p.ticks * i + tick
                pitch = midi(n.p)
                if pending[staff] is not None and pending[staff] != pitch or n.tie and pitch is None:
                    raise ValueError(f"Invalid training tie at measure {i + 1}.")
                if pitch is not None:
                    targets[a : a + n.d, staff] = pitch
                    if pending[staff] is None:
                        attacks[a, staff] = pitch
                pending[staff] = pitch if n.tie else None
    if any(pending):
        raise ValueError("Unfinished tie at end of training score.")
    edges = edges_for(p.starts, [b.pulse for b in p.bars], p.ticks)
    return targets, attacks, edges


def _wave(path: Path, p: Project):
    sr, data = wavfile.read(path)
    if (
        not 8000 <= sr <= 384000
        or data.ndim not in (1, 2)
        or data.ndim == 2
        and data.shape[1] not in (1, 2)
    ):
        raise ValueError("Provide a mono or stereo WAV between 8 and 384 kHz.")
    duration = len(data) / sr
    if abs(p.duration - duration) > 0.04 or p.starts[-1] > duration + 1 / sr:
        raise ValueError("WAV duration or score boundaries do not match this training recording.")
    samples = data.astype(np.float32, copy=False)
    if data.dtype == np.uint8:
        samples = (samples - 128) / 128
    elif np.issubdtype(data.dtype, np.signedinteger):
        samples /= float(-np.iinfo(data.dtype).min)
    elif not np.issubdtype(data.dtype, np.floating):
        raise ValueError("Use PCM or floating-point WAV.")
    if samples.ndim == 1:
        samples = samples[:, None]
    mono = samples.mean(axis=1)
    if not np.isfinite(mono).all() or np.max(np.abs(mono)) < 1e-5:
        raise ValueError("Training recording contains invalid samples or no audible signal.")
    mixture = signal.resample_poly(mono, audio.SR, sr).astype(np.float32, copy=False)
    voice = None
    if audio.MODEL.is_file():
        stereo = signal.resample_poly(samples, 2 * audio.SR, sr, axis=0).astype(np.float32, copy=False)
        if stereo.shape[1] == 1:
            stereo = np.repeat(stereo, 2, axis=1)
        voice = np.asarray(audio.separate(stereo, lambda *_: None), dtype=np.float32)
        if voice.shape != mixture.shape or not np.isfinite(voice).all():
            raise ValueError("Demucs returned an invalid or misaligned training stem.")
    return mixture, voice


def recordings(manifest_path: Path):
    """Yield mono mix, optional vocal, targets, attacks, second boundaries and A4."""
    path = Path(manifest_path)
    for row, project in _training(path):
        targets, attacks, edges = _labels(project)
        mixture, voice = _wave(path.parent / row.audio, project)
        yield mixture, voice, targets, attacks, edges, project.tuning
