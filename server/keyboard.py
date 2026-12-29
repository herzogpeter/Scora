"""Local, audio-only note decoding for keyboard and single-line recordings.

All thresholds below are listening heuristics. Confidence is an editorial
priority, not a probability of correctness or a claim about the player's hands.
"""

from dataclasses import replace

import numpy as np
from scipy import fft, ndimage, signal

from .performance import Hit

SR = 22050


def _levels(y, dt, count):
    starts = np.minimum(len(y), np.rint(np.arange(count + 1) * dt * SR).astype(int))
    # Keep peak working memory bounded for long source takes.
    energy = np.zeros(count)
    for a in range(0, count, 4096):
        b = min(a + 4096, count)
        segment = y[starts[a] : starts[b]]
        summed = np.r_[0, np.cumsum(segment * segment, dtype=float)]
        energy[a:b] = np.diff(summed[starts[a : b + 1] - starts[a]])
    return np.sqrt(np.maximum(0, energy) / np.maximum(1, np.diff(starts)))


def _runs(mask):
    bounds = np.flatnonzero(np.diff(np.r_[False, mask, False]))
    return bounds.reshape(-1, 2)


def _events(p, att, levels, dt):
    """Separate attacks from rearticulations and bridge brief frame dropouts."""
    active = ndimage.minimum_filter1d(ndimage.maximum_filter1d(p, 3, mode="nearest"), 3, mode="nearest")
    threshold = max(0.000015, float(np.percentile(levels, 95)) * 0.004)
    for a, b in _runs((active > 0.19) & (levels > threshold)):
        if (b - a) * dt < 0.043:
            continue
        left, right = max(0, a - 4), min(len(p), b + 1)
        peaks = (
            signal.find_peaks(
                np.r_[0, att[left:right], 0], height=0.51, distance=max(1, round(0.07 / dt))
            )[0]
            + left
            - 1
        )
        first = next((t for t in peaks if t <= a + 5), a)
        start = max(a, first)
        if start >= b:
            continue
        cuts = [
            t
            for t in peaks
            if t > start + 4
            and t < b - 3
            and np.max(p[t : min(t + 8, b)]) > 0.32
            and ((b - t) * dt > 0.075 or att[t] > 0.75)
        ]
        for end in [*cuts, b]:
            if end <= start:
                continue
            onset = att[max(0, start - 4) : min(start + 4, end)].max()
            peak = float(p[start:end].max())
            mean = float(p[start:end].mean())
            if (end - start) * dt >= 0.042 and peak >= 0.29 and (mean > 0.30 or onset > 0.45):
                yield int(start), int(end), mean, float(onset), peak
            start = end


def _strength(y, start, end, pitch, tuning):
    """Measure direct pitch support relative to the loudest local partial."""
    a = round(start * SR)
    x = y[a : min(round(end * SR), a + 4096)]
    if len(x) < 32:
        return 0.0
    mag = abs(fft.rfft(x * np.hanning(len(x)), 8192))
    target = tuning * 2 ** ((pitch - 69) / 12) * 8192 / SR
    width = max(1, round(0.022 * target))
    band = mag[max(1, round(target) - width) : round(target) + width + 1]
    return float(band.max() / max(1e-8, mag.max())) if len(band) else 0.0


def candidates(frames, y, tuning):
    """Return pitched candidates for any ensemble, without assigning instruments."""
    probs, onsets, dt = frames
    duration = len(y) / SR
    count = min(len(probs), int(np.ceil(duration / dt)))
    if not count:
        return []
    levels = _levels(y, dt, count)
    if levels.max() < 0.000015:
        return []
    scale = max(float(np.percentile(levels, 95)), 0.0001)
    raw = []
    for k in np.flatnonzero(probs[:count].max(axis=0) >= 0.29):
        pitch = int(k) + 21
        for a, b, mean, attack, peak in _events(probs[:count, k], onsets[:count, k], levels, dt):
            start = a * dt
            end = min(duration, b * dt)
            if end - start < 0.04:
                continue
            direct = _strength(y, start, end, pitch, tuning)
            if (direct < 0.045 and peak < 0.49) or (peak < 0.41 and direct < 0.24 and mean < 0.34):
                continue
            clarity = min(1.0, direct * 2)
            confidence = min(0.96, 0.47 * mean + 0.25 * attack + 0.17 * peak + 0.11 * clarity)
            velocity = int(
                np.clip(round(30 + 46 * attack + 28 * np.sqrt(levels[a:b].max() / scale)), 1, 127)
            )
            raw.append((Hit(start, end, pitch, "", confidence, velocity), direct, mean))
    # Suppress quiet overtones when a much stronger lower source is present.
    # A loud upper fundamental or a comparably strong estimate survives.
    result = []
    active = []
    for hit, direct, mean in sorted(raw, key=lambda r: (round(r[0].start / 0.055), r[0].pitch)):
        active = [r for r in active if r[0].end > hit.start + 0.025]
        if (
            mean < 0.47
            and direct < 0.52
            and any(
                hit.pitch - low.pitch in (12, 19, 24, 28, 31, 34, 36)
                and low_mean > mean + 0.105
                and low_direct > direct * 1.45
                for low, low_direct, low_mean in active
            )
        ):
            continue
        active.append((hit, direct, mean))
        result.append(hit)
    return sorted(result, key=lambda h: (h.start, h.pitch))


def _split(chord, centers):
    """Try contiguous hand divisions. Penalize stretches, drift and unnecessary splits."""

    def cost(group, hand):
        if not group:
            return 0.0
        span = group[-1].pitch - group[0].pitch
        center = sum(h.pitch for h in group) / len(group)
        outside = sum(max(0, (h.pitch - 59) if hand == 0 else (60 - h.pitch)) for h in group)
        return (
            max(0, span - 12) ** 2
            + 5 * max(0, len(group) - 5)
            + 0.09 * abs(center - centers[hand])
            + 0.16 * outside
            + 0.38
        )

    costs = [cost(chord[:i], 0) + cost(chord[i:], 1) for i in range(len(chord) + 1)]
    best = min(range(len(costs)), key=costs.__getitem__)
    second = sorted(costs)[1]
    return best, min(1.0, 0.60 + 0.22 * (second - costs[best]))


def hands(notes):
    """Allocate an onset cluster as a unit while preserving independent releases."""
    centers = [48.0, 69.0]
    result = []
    i = 0
    previous = []
    while i < len(notes):
        j = i + 1
        while j < len(notes) and notes[j].start - notes[i].start <= 0.048:
            j += 1
        chord = sorted(notes[i:j], key=lambda h: h.pitch)
        split, certainty = _split(chord, centers)
        # Overlapping tails from several notes under a new attack are a clue
        # only. There is no independent damper signal in a mixed recording.
        previous = [h for h in previous if h.end > notes[i].start + 0.16]
        pedal = (
            len(chord) >= 2 and len({h.pitch for h in previous if h.start < notes[i].start - 0.22}) >= 3
        )
        for k, group in enumerate((chord[:split], chord[split:])):
            if not group:
                continue
            center = sum(h.pitch for h in group) / len(group)
            centers[k] = 0.65 * centers[k] + 0.35 * center
            for h in group:
                result.append(
                    replace(
                        h,
                        track="lh" if k == 0 else "rh",
                        confidence=h.confidence * certainty,
                        technique="possible pedal" if pedal and h is chord[0] else h.technique,
                    )
                )
        previous.extend(chord)
        i = j
    return sorted(result, key=lambda h: (h.start, h.pitch))


def _solo(frames, y):
    """Combine the strongest Basic Pitch line with independent periodicity.

    Periodicity covers the central register. Outside it the neural model
    remains available. A pitch must remain stable for several frames.
    """
    probs, onsets, dt = frames
    count = min(len(probs), int(np.ceil(len(y) / SR / dt)))
    if count == 0:
        return []
    probs = probs[:count]
    levels = _levels(y, dt, count)
    gate = max(0.00002, np.percentile(levels, 95) * 0.01)
    if levels.max() <= gate:
        return []
    times, pitch, q, rms = frames.track()
    pick = np.searchsorted(times, np.arange(count) * dt).clip(0, len(times) - 1)
    f = ndimage.median_filter(pitch, 5)[pick]
    k = np.rint(f).astype(int) - 21
    stable = (q[pick] > 0.77) & (rms[pick] > gate) & (k >= 0) & (k < 88)
    row = np.arange(count)
    best = probs.argmax(axis=1)
    alternate = probs[row, k.clip(0, 87)]
    use = stable & (
        (alternate > 0.15) | (probs[row, best] < 0.29) | ((q[pick] > 0.94) & (alternate > 0.055))
    )
    choice = np.where(use, k, best)
    strength = np.where(use, 0.40 * probs[row, choice] + 0.60 * q[pick], probs[row, choice])
    seq = np.where((strength > 0.24) & (levels > gate), choice + 21, 0)
    seq = ndimage.median_filter(seq, 5, mode="nearest")
    boundaries = np.r_[0, np.flatnonzero(np.diff(seq)) + 1, count]
    result = []
    for a, b in zip(boundaries, boundaries[1:]):
        number = int(seq[a])
        if not number or (b - a) * dt < 0.045:
            continue
        att = onsets[a:b, number - 21]
        peaks = signal.find_peaks(att, height=0.61, distance=max(1, round(0.08 / dt)))[0] + a
        cuts = [int(t) for t in peaks if min(t - a, b - t) * dt > 0.065]
        for start, end in zip([a, *cuts], [*cuts, b]):
            velocity = round(
                38 + 64 * float(np.max(onsets[max(0, start - 3) : min(start + 4, end), number - 21]))
            )
            conf = float(np.clip(strength[start:end].mean(), 0, 0.97))
            result.append(
                Hit(
                    float(start * dt), min(float(end * dt), len(y) / SR), number, "solo", conf, velocity
                )
            )
    return result


def detect(frames, y, tuning, profile):
    if profile == "solo":
        return _solo(frames, y)
    if profile == "piano":
        return hands(candidates(frames, y, tuning))
    raise ValueError("Choose a solo or piano profile.")
