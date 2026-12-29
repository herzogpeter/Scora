"""Keep reference note F1 separate from evidence observable in the recording."""

from collections import Counter
from functools import lru_cache
from pathlib import Path

import numpy as np
from scipy.fft import next_fast_len, rfft
from scipy.io import wavfile

from .ensemble import EnsembleScore
from .ensemble_export import PPQ, _performed


def _symbols(score):
    slots = {track.id: i for i, track in enumerate(score.tracks)}
    return Counter(
        (i, slots[n.track], round(n.start, 6), round(n.pitch + n.cents / 100, 6), round(n.duration, 6))
        for i, bar in enumerate(score.bars)
        for n in bar.notes
    )


def compare(score: EnsembleScore, reference: EnsembleScore) -> dict:
    """Compare written symbols by corresponding bar and staff order, including unisons.

    A tied continuation counts as one written symbol. Performance offsets and swing
    affect listening only. Rounding suppresses floating-point tuplet noise.
    """
    if len(score.bars) != len(reference.bars):
        raise ValueError("Use the same bar count, including any repeats and cuts.")
    if len(score.tracks) != len(reference.tracks):
        raise ValueError("Use the same staff count and put both scores in matching staff order.")
    actual, expected = _symbols(score), _symbols(reference)
    a, r = actual.total(), expected.total()
    hits = (actual & expected).total()
    return dict(
        matched=hits,
        estimated=a,
        reference=r,
        precision=hits / a if a else None,
        recall=hits / r if r else None,
        f1=2 * hits / (a + r) if a + r else None,
    )


@lru_cache(maxsize=3)
def _analysis(path, mtime, ctime, size):
    """Cache by file identity and time/pitch, never project ID or revision alone."""
    sr, pcm = wavfile.read(path, mmap=True)
    if pcm.dtype != np.int16 or pcm.ndim != 1 or not 8000 <= sr <= 48000:
        raise ValueError("Expected a Scora mono PCM recording.")

    @lru_cache(maxsize=128)
    def spectrum(center, width):
        a = max(0, center - width // 2)
        x = pcm[a : a + width].astype(np.float32) / 32768
        if len(x) < 32 or np.mean(x * x) < 1e-8:
            return None
        nfft = next_fast_len(2 * len(x), real=True)
        energy = np.abs(rfft(x * np.hanning(len(x)).astype(np.float32), n=nfft))
        return energy / max(1e-8, energy.max()), nfft / sr

    @lru_cache(maxsize=16384)
    def support(start, end, hz):
        if start >= len(pcm) or end <= start or hz >= sr / 2:
            return None
        length = end - start
        width = min(round(sr * 0.16), max(round(sr * 0.05), length))
        positions = (0.25, 0.5, 0.75) if length > sr * 0.30 else (0.5,)
        values = []
        for fraction in positions:
            center = start + round(fraction * length)
            if center >= len(pcm):
                continue
            frame = spectrum(center, width)
            if frame is None:
                values.append(0.0)
                continue
            magnitudes, bins_per_hz = frame
            value = 0.0
            for h, weight in enumerate((1.0, 0.22, 0.14, 0.08), start=1):
                k = round(h * hz * bins_per_hz)
                # Contrast with neighbouring semitones or the window's resolution limit.
                gap = max(round(1.8 * sr / width * bins_per_hz), round(k * 0.055))
                if k + gap >= len(magnitudes):
                    break
                tone = float(magnitudes[k])
                sides = max(magnitudes[max(0, k - gap)], magnitudes[k + gap])
                value += weight * min(1, max(0, tone - sides) / max(0.06, tone))
            values.append(min(1, value))
        return sum(values) / len(values) if values else None

    return sr, support


def recording_agreement(score: EnsembleScore, folder: Path) -> float | None:
    """Mean spectral support, 0–100. No reference, instrument identification or missing-note test.

    Inspect up to 4,096 stratified pitched symbols. Each gets one vote
    averaging 1–3 Hann-window spectra over its performed interval. A prominent
    fundamental provides up to 100 points. Overtones alone provide at most 44.
    Silent frames give zero. Drums and intervals outside the recording are omitted.
    """
    path = folder / "audio.wav"
    try:
        st = path.stat()
        sr, support = _analysis(path, st.st_mtime_ns, st.st_ctime_ns, st.st_size)
    except (OSError, ValueError, EOFError):
        return None
    pitched = {t.id for t in score.tracks if t.family != "drums" and t.clef != "percussion"}
    count = sum(n.track in pitched for bar in score.bars for n in bar.notes)
    # Deterministic jitter avoids inspecting only the top note of each similar chord.
    if count > 4096:
        bins = np.arange(4097) * count // 4096
        selection = set(np.random.default_rng(5701).integers(bins[:-1], bins[1:]))
    else:
        selection = None
    votes = []
    j = 0
    for bar in score.bars:
        scale = sr * (bar.end - bar.start) / (PPQ * bar.quarters)
        for n in bar.notes:
            if n.track not in pitched:
                continue
            j += 1
            if selection is not None and j - 1 not in selection:
                continue
            a = round(sr * bar.start + scale * _performed(bar, n.start + n.offset))
            b = round(sr * bar.start + scale * _performed(bar, n.start + n.duration))
            hz = score.tuning * 2 ** ((n.pitch + n.cents / 100 - 69) / 12)
            value = support(a, b, hz)
            if value is not None:
                votes.append(value)
    return round(float(100 * sum(votes) / len(votes)), 1) if votes else None
