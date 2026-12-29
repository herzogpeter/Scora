"""Approximate orchestral family stems from one recording.

Soft harmonic masks compete for the *recorded* complex spectrum. No score
render or isolated instrument audio enters the separator. Preserve the
unexplained component for comparing the result against the original mix.
"""

from functools import lru_cache

import numpy as np
from scipy.fft import irfft, rfft

from .audio import SR
from .ensemble import Track
from .performance import Hit

_SIZE = 4096
_HOP = _SIZE // 4
_BATCH = 64
_WINDOW = np.hanning(_SIZE + 1)[:-1].astype(np.float32)
_BINS = _SIZE // 2 + 1


def family(track: Track) -> str:
    if track.family == "woodwind":
        return "woodwinds"
    if track.family == "voice":
        return "voices"
    if track.family == "brass":
        return "brass"
    if track.family in {"strings", "bass", "guitar"}:
        return "strings"
    return "percussion"


@lru_cache(maxsize=384)
def _partials(root):
    profile = np.zeros(_BINS, np.float32)
    for k in range(1, 21):
        center = k * root
        if center >= _BINS:
            break
        spread = np.hypot(0.95, center * 0.013)
        lo, hi = max(1, int(center - 3 * spread)), min(_BINS, int(center + 3 * spread) + 1)
        z = (np.arange(lo, hi) - center) / spread
        profile[lo:hi] += np.exp(-0.5 * z**2) / k**0.72
    return profile


def _shares(h, labels, count):
    # Keep the assigned desk dominant, but retain support for other families
    # when a trained classifier is ambiguous. Repeated desks share one vote.
    alternatives = np.zeros(count, np.float32)
    for alt in h.alternatives:
        index = labels.get(alt["track"])
        if index is not None:
            alternatives[index] = max(alternatives[index], alt["support"])
    confidence = min(1, max(0, h.confidence))
    alternatives *= (1 - confidence) * 0.5 / max(alternatives.sum(), 1e-6)
    alternatives[labels[h.track]] += 0.5 + 0.5 * confidence
    return alternatives * (0.4 + 0.6 * confidence)


def _frames(signal, indices, valid):
    return rfft(signal[indices] * valid * _WINDOW, axis=-1)


def separate(
    y: np.ndarray, stereo: np.ndarray | None, hits: list[Hit], parts: list[Track], tuning: float
) -> dict[str, np.ndarray]:
    """Return selected families plus residual. Inputs are mono and optional stereo at SR."""
    names = list(dict.fromkeys(family(t) for t in parts))
    labels = {t.id: names.index(family(t)) for t in parts}
    stems = np.zeros((len(names), len(y)), np.float32)
    result = dict(zip(names, stems, strict=True))
    residual = np.array(y, dtype=np.float32, copy=True)
    result["residual"] = residual
    ordered = sorted((h for h in hits if h.track in labels and h.end > h.start), key=lambda h: h.start)
    if not len(y) or not ordered:
        return result
    if stereo is not None and (
        stereo.shape != (len(y), 2) or np.array_equal(stereo[:, 0], stereo[:, 1])
    ):
        stereo = None

    # Carry the previous spectrum and active events across batches. Each
    # frame is transformed just once, including at both boundaries.
    i = 0
    active = []
    last = np.zeros(_BINS, np.float32)
    for a in range(_HOP - _SIZE, len(y), _HOP * _BATCH):
        starts = np.arange(a, min(len(y), a + _HOP * _BATCH), _HOP)
        times = (starts + _SIZE // 2) / SR
        index = starts[:, None] + np.arange(_SIZE)
        valid = (index >= 0) & (index < len(y))
        index = index.clip(0, len(y) - 1)
        mix = _frames(y, index, valid)
        mag = abs(mix)
        transient = np.maximum(0, np.diff(mag, axis=0, prepend=last[None, :])) / (mag + 1e-8)
        last = mag[-1].copy()
        pan = None
        if stereo is not None:
            left = abs(_frames(stereo[:, 0], index, valid))
            right = abs(_frames(stereo[:, 1], index, valid))
            pan = (right - left) / (right + left + 1e-8)
        weights = np.zeros((len(names), *mix.shape), np.float32)
        while i < len(ordered) and ordered[i].start < times[-1] + 0.09:
            h = ordered[i]
            root = tuning * 2 ** ((h.pitch + h.cents / 100 - 69) / 12) * _SIZE / SR
            if 0 < root < _BINS - 1:
                active.append((h, root, _shares(h, labels, len(names))))
            i += 1
        active = [entry for entry in active if entry[0].end > times[0] - 0.13]
        for h, root, shares in active:
            # Half-window margins include attacks and release tails.
            lo, hi = np.searchsorted(times, [h.start - 0.09, h.end + 0.13])
            if lo == hi:
                continue
            offset = times[lo:hi] - h.start
            attack = np.clip((offset + 0.09) / 0.09, 0, 1)
            release = np.clip((h.end + 0.13 - times[lo:hi]) / 0.13, 0, 1)
            envelope = (attack * release).astype(np.float32)
            template = _partials(round(root, 3))[None, :] * envelope[:, None]
            if pan is not None:
                # Infer stereo placement from the fundamental without a seating chart.
                c = round(root)
                center = slice(max(1, c - 1), c + 2)
                m = mag[lo:hi, center]
                position = (m * pan[lo:hi, center]).sum(axis=1) / (m.sum(axis=1) + 1e-8)
                template /= 1 + 5 * (pan[lo:hi] - position[:, None]) ** 2
            for j in np.flatnonzero(shares):
                target = weights[j, lo:hi]
                target += shares[j] * template
                if names[j] == "percussion":
                    rise = np.clip(1 - abs(offset) / 0.09, 0, 1) * envelope
                    target += 0.045 * shares[j] * rise[:, None] * transient[lo:hi]
        weights /= 0.052 + weights.sum(axis=0)
        # Periodic Hann analysis/synthesis at quarter hop has squared sum 3/2.
        audio = irfft(mix[None, :, :] * weights, n=_SIZE, axis=-1)
        audio *= _WINDOW / 1.5
        for k, start in enumerate(starts):
            left = max(0, start)
            right = min(start + _SIZE, len(y))
            stems[:, left:right] += audio[:, k, left - start : right - start]
    for channel in stems:
        residual -= channel
    return result
