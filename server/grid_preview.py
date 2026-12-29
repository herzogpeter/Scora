"""Quick local timing and pitch-reference suggestions before full separation."""

import shutil
import subprocess

import imageio_ffmpeg
import numpy as np
from scipy import signal

from .alignment import tempo_candidates


def suggest(y, sr):
    if len(y) < sr or not np.isfinite(y).all() or abs(y).max() < 1e-5:
        raise ValueError("A preview needs at least one second of audible music.")
    size = 8192
    frames = np.lib.stride_tricks.sliding_window_view(np.pad(y, (0, size)), size)[:: sr // 10]
    phase = complex()
    for i in range(0, len(frames), 48):
        amps = abs(np.fft.rfft(frames[i : i + 48] * np.hanning(size), size * 2))[:, :1500]
        rows, k = np.where(
            (amps > np.roll(amps, 1, axis=1))
            & (amps > np.roll(amps, -1, axis=1))
            & (amps > amps.max(axis=1, keepdims=True) * 0.18)
        )
        valid = (k > 120) & (k < 1499)
        rows, k = rows[valid], k[valid]
        a, b, c = [amps[rows, k + j] for j in (-1, 0, 1)]
        freq = (k + 0.5 * (a - c) / (a + c - 2 * b + 1e-12)) * sr / (2 * size)
        phase += np.sum(b * np.exp(2j * np.pi * 12 * np.log2(freq / 440)))
    fine = np.angle(phase) / (2 * np.pi)
    choices = [round(2 * 440 * 2 ** ((fine + j) / 12)) / 2 for j in (0, -1, -2, 1)]
    # Accent periodicity can suggest several defensible bar groupings.
    hop = sr // 100
    env = np.max(abs(y[: len(y) // hop * hop].reshape(-1, hop)), axis=1)
    attack = np.maximum(0, np.diff(env))
    tempi = tempo_candidates(y, sr)
    beat = 60 * sr / tempi[0] / hop
    peaks = signal.find_peaks(attack, distance=max(1, round(beat * 0.5)))[0]
    best = []
    for meter, beats in [("2/4", 2), ("3/4", 3), ("4/4", 4), ("6/8", 3)]:
        group = beat * beats
        period = round(group)
        score = np.zeros(period)
        np.add.at(score, np.round(peaks % group).astype(int) % period, attack[peaks])
        k = score.argmax()
        best.append((float(score[k] * beats), meter, round(k * hop / sr, 3)))
    return dict(
        tempi=tempi[:4],
        tuning=[x for x in choices if 390 <= x <= 466],
        meters=[dict(meter=m, first=t) for _, m, t in sorted(best, reverse=True)],
    )


def preview(path):
    sr = 22050
    out = subprocess.run(
        [
            shutil.which("ffmpeg") or imageio_ffmpeg.get_ffmpeg_exe(),
            "-nostdin",
            "-v",
            "error",
            "-protocol_whitelist",
            "file,pipe",
            "-i",
            str(path),
            "-vn",
            "-t",
            "60",
            "-ar",
            str(sr),
            "-ac",
            "1",
            "-f",
            "f32le",
            "-",
        ],
        check=True,
        capture_output=True,
        timeout=60,
    )
    return suggest(np.frombuffer(out.stdout, dtype="float32"), sr)
