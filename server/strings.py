"""Pitch-guided harmonic unmixing for inner parts of a small ensemble."""

import wave
from contextlib import ExitStack

import numpy as np
from scipy import fft, ndimage, signal

from .alignment import edges_for
from .music import grid, midi

FRAME = 4096
HOP = 1024


def partials(sr, tuning):
    """Overlapping pitch masks, widened at high frequencies for vibrato."""
    masks = np.zeros((109, FRAME // 2 + 1), np.float32)
    bins = np.arange(masks.shape[1])
    for pitch in range(30, 95):
        f = tuning * 2 ** ((pitch - 69) / 12) * FRAME / sr
        for h in range(1, 17):
            center = h * f
            if center >= len(bins):
                break
            sigma = np.hypot(0.82, 0.011 * center)
            lo = max(0, int(center - 4 * sigma))
            hi = int(center + 4 * sigma + 1)
            masks[pitch, lo:hi] += np.exp(-0.5 * ((bins[lo:hi] - center) / sigma) ** 2) / h**1.35
    return masks


def harmonic_evidence(audio, edges, tuning, sr):
    """Estimate relative pitch strength by jointly fitting overlapping harmonics.

    Seeding all pitch templates lets quieter fundamentals re-enter the candidate
    pool. Multiplicative nonnegative least-squares updates divide shared partials
    between contenders instead of counting the same overtone as a second source.
    """
    spectra = partials(sr, tuning)[21:]
    spectra /= np.maximum(1e-6, np.linalg.norm(spectra, axis=1, keepdims=True))
    overlap = spectra @ spectra.T
    win = np.hanning(FRAME).astype(np.float32)
    evidence = np.zeros((len(edges) - 1, 88), np.float32)
    for a in range(0, len(evidence), 128):
        slots = evidence[a : a + 128]
        starts = edges[a : a + len(slots)]
        width = edges[a + 1 : a + 1 + len(slots)] - starts
        centers = ((starts[:, None] + width[:, None] * [0.22, 0.5, 0.78]) * sr).astype(int)
        indices = centers[..., None] + np.arange(FRAME) - FRAME // 2
        frames = audio[np.clip(indices, 0, len(audio) - 1)]
        frames[(indices < 0) | (indices >= len(audio))] = 0
        magnitude = np.abs(fft.rfft(frames * win, axis=-1)).mean(axis=1)
        projection = magnitude @ spectra.T
        activation = projection.copy()
        for _ in range(10):
            activation *= projection / (activation @ overlap + 1e-6)
        slots[:] = activation / np.maximum(0.2, activation.max(axis=1, keepdims=True))
    return evidence


def write_strings(path, audio, bars, starts, tuning, sr, progress):
    """Render approximate violin stems by soft masking the ensemble recording.

    The competitors include the bass and the vocal line to downweight harmonic
    overlap. Masking uses the original complex STFT, never a synthesized note.
    """
    masks = partials(sr, tuning)
    # A flattened envelope lets upper partials through on bright string tones.
    np.sqrt(masks, out=masks)
    notes = np.concatenate(
        [np.array([[midi(p) or 0 for p in part] for part in grid(bar)], np.int16) for bar in bars],
        axis=1,
    )
    ticks = notes.shape[1] // len(bars)
    edges = edges_for(starts, [b.pulse for b in bars], ticks)
    size = HOP * 96
    with ExitStack() as stack:
        files = [stack.enter_context(wave.open(str(path / f"violin{i}.wav"), "wb")) for i in (1, 2)]
        for out in files:
            out.setparams((1, 2, sr, 0, "NONE", ""))
        for a in range(0, len(audio), size):
            progress(95 + int(2 * a / len(audio)), "Separating violin estimates")
            b = min(a + size, len(audio))
            lo = max(0, a - FRAME)
            clip = audio[lo : b + FRAME]
            if len(clip) < FRAME:
                clip = np.pad(clip, (0, FRAME - len(clip)))
            _, ts, z = signal.stft(clip, fs=sr, nperseg=FRAME, noverlap=FRAME - HOP)
            pos = np.searchsorted(edges, ts + lo / sr, side="right") - 1
            voices = notes[:, np.clip(pos, 0, notes.shape[1] - 1)]
            voices[:, (pos < 0) | (pos >= notes.shape[1])] = 0
            weights = masks[voices]
            share = weights[1:3] / (0.055 + weights.sum(axis=0))
            share = ndimage.gaussian_filter1d(share, 0.7, axis=1)
            for dst, part in zip(files, share):
                _, audio_part = signal.istft(z * part.T, fs=sr, nperseg=FRAME, noverlap=FRAME - HOP)
                dst.writeframes(
                    (np.clip(audio_part[a - lo : b - lo], -1, 1) * 32767).astype("<i2").tobytes()
                )
