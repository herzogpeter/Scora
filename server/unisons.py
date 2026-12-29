"""Conservative recovery of shared written pitches from a single recording.

A single source at a fixed pan may vary in pitch, amplitude and phase while
keeping its left/right transfer stable. Two separately placed sources drifting
relative to each other can break that relation at multiple harmonics. This
cue is inconclusive in a hall, so additions remain reviewable hypotheses.
"""

from bisect import bisect_left
from dataclasses import replace

import numpy as np
from scipy.fft import rfft

from .audio import SR
from .ensemble import Track
from .performance import Hit


def _spatial(stereo, h, tuning, neighbors):
    """Test temporal coherence separately at each uncontaminated partial."""
    a, b = max(0, round(h.start * SR)), min(len(stereo), round(h.end * SR))
    if b - a < 0.20 * SR:
        return False
    root = tuning * 2 ** ((h.pitch + h.cents / 100 - 69) / 12)
    width = min((b - a) // 3, max(1536, round(12 * SR / root)), 4096)
    freq = root * np.arange(1, 7)
    valid = freq < 0.46 * SR
    # An independently detected lower line can itself explain the observed
    # fundamental. Similarly discount harmonics shared with other pitches.
    for other in neighbors:
        hz = tuning * 2 ** ((other.pitch + other.cents / 100 - 69) / 12)
        harmonic = np.maximum(1, np.rint(freq / hz))
        distance = abs(freq - hz * harmonic)
        valid &= distance > np.maximum(1.2 * SR / width, 0.026 * freq)
    if not valid[0] or valid.sum() < 2:
        return False
    # Ignore endpoints, where the attack may be weak or another line entering.
    starts = a + np.rint(np.linspace(0.10, 0.90, 7) * (b - a - width)).astype(int)
    frames = np.stack([stereo[i : i + width] for i in starts])
    frames = frames * np.hanning(width).astype(np.float32)[None, :, None]
    spectra = rfft(frames, n=4096, axis=1)
    targets = np.rint(freq[valid] * 4096 / SR).astype(int)
    bins = targets[:, None] + np.arange(-2, 3)
    coeff = spectra[:, bins.clip(1, 2047)]
    power = (abs(coeff) ** 2).sum(axis=3)
    # Pick the same frequency bin for both channels. Independent maxima
    # would turn two adjacent pitches into apparent decorrelation.
    choose = power.argmax(axis=2)
    pair = coeff[np.arange(len(starts))[:, None], np.arange(len(targets))[None, :], choose]
    energy = (abs(pair) ** 2).sum(axis=2)
    floor = np.maximum(1e-12, 0.01 * energy[:, 0].max())
    if np.median(energy[:, 0]) <= max(floor, 0.018 * abs(spectra).max() ** 2):
        return False
    # Nearby bands reject broad transient noise. Require both channels to
    # contribute enough power to measure phase reliably.
    flank = min(round(0.4 * targets[0]), max(4, round(2.5 * 4096 / width)))
    side = targets[:, None] + np.array([-flank, flank])
    noise = (abs(spectra[:, side.clip(1, 2047)]) ** 2).sum(axis=3).mean(axis=2)
    stable = ((energy > floor) & (energy > 5 * noise)).sum(axis=0) >= 5
    strengths = (abs(pair) ** 2).sum(axis=0)
    stable &= strengths.min(axis=1) > 0.04 * strengths.max(axis=1)
    left, right = pair[:, :, 0], pair[:, :, 1]
    cross = abs((left * right.conj()).sum(axis=0)) ** 2
    coherence = cross / (strengths[:, 0] * strengths[:, 1] + 1e-16)
    independent = stable & (coherence < 0.91)
    return bool(independent[0] and independent.sum() >= 2)


def _stacks(y, h, tuning, neighbors):
    """Require two resolved harmonic ladders with stable, proportional detuning.

    Multiple partials and two time windows guard against single vibrato sidebands,
    changing pitch halfway through a sustain and short-lived spectral leakage.
    """
    root = tuning * 2 ** ((h.pitch + h.cents / 100 - 69) / 12)
    a, b = max(0, round(h.start * SR)), min(len(y), round(h.end * SR))
    n = min(32768, int(0.7 * (b - a)))
    if n < SR * 0.36:
        return False
    for other in neighbors:
        ratio = root / (tuning * 2 ** ((other.pitch + other.cents / 100 - 69) / 12))
        if abs(ratio - round(ratio)) < 0.03 * ratio:
            return False
    size = 1 << (2 * n - 1).bit_length()
    bin_width = SR / size
    window = np.hanning(n)
    previous = None
    for start in (a, b - n):
        mag = abs(rfft(window * y[start : start + n], n=size))
        candidates = (
            np.flatnonzero(
                (mag[1:-1] > mag[:-2])
                & (mag[1:-1] > mag[2:])
                & (mag[1:-1] > max(mag.max() * 0.04, 1e-9))
            )
            + 1
        )
        hz = candidates * bin_width
        matched = 0
        for k in range(1, 7):
            subset = candidates[abs(hz - k * root) < 0.022 * k * root]
            if len(subset) < 2:
                if k == 1:
                    return False
                continue
            loudest = subset[np.argsort(-mag[subset])[:2]]
            pair = np.sort(loudest) * bin_width / k
            if mag[loudest[1]] < 0.19 * mag[loudest[0]]:
                if k == 1:
                    return False
                continue
            if k == 1:
                if not max(2.4 * SR / n, root * 0.003) <= pair[1] - pair[0] <= 0.017 * root:
                    return False
                if previous is not None and max(abs(previous - pair)) > 1.5 * bin_width:
                    return False
                previous = pair
            elif max(abs(pair - previous)) < 1.1 * bin_width:
                matched += 1
        if matched < 2:
            return False
    return True


def _choice(h, parts, melodic, previous, starts, lines, mono):
    """Bridge nearby active lines without assuming that a resting player participates."""
    candidates = []
    sounding = []
    probabilities = {alt["track"]: alt["support"] for alt in h.alternatives}
    for t in parts:
        times = starts[t.id]
        i = bisect_left(times, h.start)
        before = previous.get(t.id)
        after = lines[t.id][i] if i < len(times) else None
        occupied = False
        if before is not None and before.end > h.start:
            occupied = True
            sounding.append(before)
        while i < len(times) and times[i] < h.end:
            other = lines[t.id][i]
            occupied = True
            if other is not h:
                sounding.append(other)
            i += 1
        if t.id not in melodic or occupied or t.id == h.track or not t.low <= h.pitch <= t.high:
            continue
        support = probabilities.get(t.id, 0)

        def link(neighbor, gap):
            if gap > 0.8 or neighbor.confidence < 0.25 or neighbor.technique == "possible unison":
                return 0
            return max(0, 1 - abs(neighbor.pitch - h.pitch) / 10 - gap * 0.65)

        prior = 0 if before is None else link(before, h.start - before.end)
        following = 0 if after is None else link(after, after.start - h.end)
        if mono and not (prior > 0 and following > 0):
            continue
        if (
            len(parts) == 2
            or (prior > 0 and following > 0)
            or (support >= 0.10 and max(prior, following) > 0.35)
        ):
            candidates.append((prior + following + support, t.id))
    if not candidates or any(n.pitch == h.pitch for n in sounding):
        return None, sounding
    candidates.sort(reverse=True)
    if len(candidates) > 1 and candidates[0][0] - candidates[1][0] < 0.22:
        return None, sounding
    return candidates[0][1], sounding


def recover(assigned: list[Hit], parts: list[Track], y, tuning, stereo=None) -> list[Hit]:
    """Keep original events, adding at most one low-confidence double per attack."""
    if len(parts) < 2 or (stereo is not None and stereo.shape != (len(y), 2)):
        return list(assigned)
    melodic = {t.id for t in parts if t.family in ("strings", "woodwind", "brass", "bass", "voice")}
    if len(melodic) < 2:
        return list(assigned)
    mono = stereo is None or np.array_equal(stereo[:, 0], stereo[:, 1])
    ordered = sorted(assigned, key=lambda h: (h.start, h.pitch, h.track))
    lines = {t.id: [] for t in parts}
    for h in ordered:
        if h.track in lines:
            lines[h.track].append(h)
    starts = {k: [n.start for n in line] for k, line in lines.items()}
    result = list(assigned)
    previous = {}
    for h in ordered:
        if h.track not in lines:
            continue
        if (
            h.track in melodic
            and h.confidence >= 0.25
            and h.end - h.start >= 0.2
            and h.technique != "possible unison"
        ):
            target, neighbors = _choice(h, parts, melodic, previous, starts, lines, mono)
            if target and (
                _stacks(y, h, tuning, neighbors) if mono else _spatial(stereo, h, tuning, neighbors)
            ):
                double = replace(
                    h,
                    track=target,
                    confidence=min(0.49, 0.57 * h.confidence),
                    technique="possible unison",
                    alternatives=[],
                )
                result.append(double)
                previous[target] = double
        if h.track not in previous or previous[h.track].end <= h.end:
            previous[h.track] = h
    return sorted(result, key=lambda h: (h.start, h.pitch, h.track))
