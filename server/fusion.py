"""Reconcile pooled section observations against a direct full-mix draft.

Masks see the same recording, so matching pitches alone cannot prove that two
players are present. Keep any doubles established by the direct decoder.
A separated-only event must explain a distinct peak in the original mix.
"""

from collections import defaultdict
from dataclasses import replace

import numpy as np
from scipy.fft import rfft

from .audio import SR
from .ensemble import Track
from .performance import Hit


def _windows(h):
    return range(int(max(0, h.start - 0.1) * 4), int((h.end + 0.1) * 4) + 1)


def _overlap(a, b):
    return min(a.end, b.end) - max(a.start, b.start)


def _hz(h, tuning):
    return tuning * 2 ** ((h.pitch + h.cents / 100 - 69) / 12)


def _independent(h, y, tuning, nearby):
    """Check persistent, locally prominent pitch energy, discounting overtones."""
    if h.confidence < 0.42 or h.end - h.start < 0.105:
        return False
    for other in nearby:
        if _overlap(h, other) <= 0.03 or other.pitch >= h.pitch:
            continue
        ratio = _hz(h, tuning) / _hz(other, tuning)
        if 2 <= round(ratio) <= 12 and abs(ratio - round(ratio)) < 0.026 * ratio:
            return False
    a, b = round(h.start * SR), min(len(y), round(h.end * SR))
    width = min(4096, (b - a) * 2 // 3)
    hz = _hz(h, tuning)
    if width < 512 or hz * width / SR < 6:
        return False
    starts = np.rint(np.linspace(a, b - width, 3)).astype(int)
    samples = np.stack([y[t : t + width] for t in starts])
    spectra = abs(rfft(samples * np.hanning(width).astype(np.float32), n=8192, axis=1))
    center = hz * 8192 / SR
    if not 2 <= center < spectra.shape[1] - 2:
        return False
    radius = max(1, int(center * 0.023))
    band = round(center)
    flank = max(radius + round(2 * 8192 / width), round(center * 0.055))
    if not flank < band < spectra.shape[1] - flank:
        return False
    main = spectra[:, band - radius : band + radius + 1].max(axis=1)
    side = spectra[:, [band - flank, band + flank]].mean(axis=1)
    # A broad noise burst has little contrast. Checking separated frames also
    # rejects boundary artifacts such as a resonant spike just after a cutoff.
    return (
        (main > 0.16 * spectra.max(axis=1)) & (main > 3.2 * side) & (main > 0.0002 * width)
    ).sum() >= 2


def _refine(h, other, y, tuning):
    """Accept only small changes towards an independently sharper mix edge."""
    hz = _hz(h, tuning)
    width = round(SR * min(0.045, max(0.019, 5 / hz)))
    window = np.hanning(width) * np.exp(-2j * np.pi * hz / SR * np.arange(width))

    def edge(t, sign):
        i = round(t * SR)
        if i < width or i + width > len(y):
            return 0
        before = abs(y[i - width : i] @ window)
        after = abs(y[i : i + width] @ window)
        return sign * (after - before) / (before + after + 1e-4 * width)

    def choose(orig, alt, sign):
        if not 0.004 <= abs(alt - orig) <= 0.069:
            return orig
        if edge(alt, sign) < max(0.36, edge(orig, sign) + 0.16):
            return orig
        # Work inside the previous interval so no neighbouring voice is clipped.
        return orig + min(0.034, abs(alt - orig) * 0.75) * sign

    start = choose(h.start, other.start, 1) if other.start > h.start else h.start
    end = choose(h.end, other.end, -1) if other.end < h.end else h.end
    if end - start < max(0.06, 0.78 * (h.end - h.start)):
        return h.start, h.end
    return start, end


def reconcile(full: list[Hit], separated: list[Hit], y, tuning, parts: list[Track]) -> list[Hit]:
    """Merge one mix and its inferred sections. Never consume a user reference."""
    instruments = {part.id: part for part in parts}
    result = [replace(h, alternatives=[dict(a) for a in h.alternatives]) for h in full]
    index = defaultdict(list)

    def register(i):
        for t in _windows(result[i]):
            index[t].append(i)

    for i in range(len(full)):
        register(i)
    matched = set()
    candidates = sorted(separated, key=lambda h: (-h.confidence, h.start, h.pitch, h.track))
    for h in candidates:
        part = instruments.get(h.track)
        if (
            not part
            or not part.low <= h.pitch <= part.high
            or h.start < 0
            or h.end <= h.start
            or h.end > len(y) / SR + 0.001
            or h.technique == "possible unison"
        ):
            continue
        indices = sorted({i for t in _windows(h) for i in index[t]})
        same = [
            i
            for i in indices
            if result[i].pitch == h.pitch
            and (_overlap(result[i], h) > 0.015 or abs(result[i].start - h.start) < 0.066)
        ]
        if same:
            # Never manufacture a double from the same tone leaking across masks.
            i = min(same, key=lambda j: (result[j].track != h.track, abs(result[j].start - h.start)))
            direct = result[i]
            if i >= len(full) or abs(h.start - direct.start) > 0.075 or h.confidence < 0.33:
                continue
            if direct.track != h.track:
                if (
                    h.confidence >= 0.5
                    and len(direct.alternatives) < 8
                    and all(a["track"] != h.track for a in direct.alternatives)
                ):
                    direct.alternatives.append(
                        dict(track=h.track, support=round(h.confidence * 0.35, 4))
                    )
                continue
            if i in matched or direct.technique == "possible unison":
                continue
            matched.add(i)
            direct.start, direct.end = _refine(direct, h, y, tuning)
            if abs(h.end - direct.end) < 0.085:
                direct.confidence += 0.10 * h.confidence * (1 - direct.confidence)
            continue
        recent = [result[j] for j in indices if _overlap(h, result[j]) > 0]
        if part.program != 46 and any(q.track == h.track for q in recent):
            continue
        if _independent(h, y, tuning, recent):
            result.append(
                replace(
                    h,
                    confidence=min(0.59, 0.78 * h.confidence),
                    alternatives=[dict(a) for a in h.alternatives],
                )
            )
            register(len(result) - 1)
    return sorted(result, key=lambda h: (h.start, h.pitch, h.track))
