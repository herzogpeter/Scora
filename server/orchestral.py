"""Conservative acoustic routing for an explicitly selected orchestral roster.

The descriptors and costs are listening heuristics, not source separation.
Unison doublings cannot be inferred from a single observed pitch. Simultaneous
lines compete globally and close alternatives reduce assignment confidence.
"""

from dataclasses import dataclass, replace

import numpy as np
from scipy.fft import rfft

from . import instruments, keyboard, lines
from .ensemble import Track
from .keyboard import SR
from .performance import Hit

# Sounding mid-registers, independent of the order of parts in a conductor score.
_CENTERS = {
    "lead": 65,
    "fl": 79,
    "ob": 72,
    "cl": 66,
    "bn": 49,
    "hn": 56,
    "tp": 68,
    "tb": 51,
    "tuba": 37,
    "timp": 45,
    "hp": 61,
    "vn1": 76,
    "vn2": 67,
    "va": 60,
    "vc": 48,
    "db": 37,
}


@dataclass(frozen=True)
class Detail:
    odd: float
    rise: float
    drum: float
    support: float


def _detail(h, y, tuning):
    """Measure the attack, odd harmonic emphasis and a 3:2 drum mode."""
    start, stop = round(h.start * SR), round(h.end * SR)
    x = y[start : min(stop, start + 4096)]
    if len(x) < 128:
        return Detail(0, 0, 0, 0)
    f = tuning * 2 ** ((h.pitch - 69) / 12)
    spectrum = abs(rfft(x * np.hanning(len(x)), n=8192))
    bins = f * 8192 / SR * np.array([1, 1.5, 2, 3, 4, 5])
    samples = np.round(bins[:, None] * [0.981, 0.99, 1, 1.01, 1.019]).astype(int)
    amps = spectrum[samples.clip(1, 4096)].max(axis=1)
    amps[bins > 4096] = 0
    base, mode, even2, odd3, even4, odd5 = amps
    odd = max(0, odd3 + odd5 - even2 - even4) / (1e-7 + amps.sum())
    drum = min(1, mode / (base + 1e-7))
    support = base / (1e-7 + spectrum.max())
    # A pitch-specific rise estimate avoids measuring an unrelated broadband
    # attack. Short notes may have no distinct attack and sustain windows.
    n = min(len(x) // 2, round(SR * 0.035))
    kernel = np.hanning(n) * np.exp(-2j * np.pi * f / SR * np.arange(n))
    early, late = abs(x[:n] @ kernel), abs(x[n : 2 * n] @ kernel)
    rise = max(0, (late - early) / (1e-7 + late))
    return Detail(float(odd), float(rise), float(drum), float(support))


def _cost(part, h, color, d):
    # Short tones and weak fundamentals are poor evidence of a natural decay.
    reliability = min(1, (h.end - h.start) / 0.24, 4 * d.support)
    decay = (1 - color.sustain) * reliability
    brightness = color.brightness
    if part.program == 47:
        return 0.22 + 1.45 * (1 - decay) + 0.9 * max(0, 0.42 - d.drum) + brightness
    if part.program == 46:
        return 0.14 + 1.72 * (1 - decay) + 0.55 * d.rise + 0.35 * d.drum
    if part.family == "woodwind":
        if part.program == 73:
            timbre = 2.7 * abs(brightness - 0.12)
        elif part.program == 71:
            timbre = 1.25 * abs(brightness - 0.35) + 1.8 * max(0, 0.21 - d.odd)
        else:
            timbre = 1.8 * abs(brightness - 0.59) + d.odd
        return 0.12 + timbre + 0.99 * decay + 0.25 * d.rise
    if part.family == "brass":
        target = 0.69 if part.program == 56 else 0.55
        return 0.19 + 2 * abs(brightness - target) + 1.18 * decay + 0.37 * d.rise
    if part.family in {"strings", "bass"}:
        # Bowed strings can start gradually. Pizzicato is possible, so
        # decaying notes are penalized less than for winds.
        return 0.13 + 1.35 * abs(brightness - 0.44) + 0.7 * decay - 0.35 * d.rise
    return 0.35


def detect(
    frames, y, tuning, parts: list[Track], stereo=None, *, learned=False, phrases_always=False
) -> list[Hit]:
    if not parts:
        return []
    harp = next((p for p in parts if p.program == 46), None)
    drums = [p for p in parts if p.program == 47]
    candidates, plucked, detail = [], [], {}
    from .orchestration import coincident_partials, vibrato

    attacks = keyboard.candidates(frames, y, tuning)
    if learned:
        from .classical import articulations

        attacks = coincident_partials(articulations(attacks, y, tuning), y, tuning)
    for h in attacks:
        available = [p for p in parts if p.low <= h.pitch <= p.high]
        if not available:
            continue
        d = _detail(h, y, tuning)
        if d.support < 0.013 and h.confidence < 0.63:
            continue
        # Keep independently decaying harp chords intact. Reserve ambiguous
        # attacks for joint assignment, including possible timpani notes.
        if harp in available:
            only_harp = len(available) == 1
            possible_drum = d.drum >= 0.18 and any(p in available for p in drums)
            if only_harp or (
                not possible_drum
                and h.end - h.start >= 0.18
                and d.support > 0.18
                and d.rise < 0.26
                and lines.features(h, y, tuning, stereo).sustain < 0.32
            ):
                plucked.append(
                    replace(h, track=harp.id, confidence=h.confidence * (0.93 if only_harp else 0.76))
                )
                continue
        candidates.append(h)
        detail[id(h)] = d

    evidence = instruments.activity(candidates, y, tuning) if learned else {}
    motion = {id(h): vibrato(y, h, tuning) for h in candidates} if learned else {}
    if learned:
        for h in candidates:
            # A repeated instrument supports more than one desk. Preserve competing readings.
            options = [
                (instruments.support(evidence[id(h)], t), t.id)
                for t in parts
                if t.low <= h.pitch <= t.high
            ]
            h.alternatives = [
                dict(track=name, support=round(prob, 4))
                for prob, name in sorted(options, reverse=True)[:4]
            ]

    def prior(part, hit, color):
        if part.family == "voice":
            # The optional lead favors a sustained central line with vocal formants.
            return (
                0.17 + abs(color.pan) * 0.75 + 1.55 * (1 - color.sustain) + abs(0.45 - color.brightness)
            )
        cost = _cost(part, hit, color, detail[id(hit)])
        if not learned:
            return cost
        p = instruments.support(evidence[id(hit)], part)
        bowed = motion[id(hit)] if part.family in ("strings", "bass") else 0.0
        return 0.64 * cost - 0.60 * np.log((p + 0.04) / 0.12) - 0.85 * bowed

    from . import phrases, unisons

    decoder = (phrases.assign if phrases_always else phrases.adaptive) if learned else lines.assign
    assigned = decoder(
        candidates, parts, y, tuning, stereo, centers=_CENTERS, prior=prior, ordered=False
    )
    if learned:
        assigned = unisons.recover(assigned, parts, y, tuning, stereo)
    return sorted(assigned + plucked, key=lambda h: (h.start, h.pitch))
