"""Independent attack detectors for drum kit lanes. No pitch model required."""

import numpy as np
from scipy import signal

from .audio import SR
from .performance import Hit

# Filter transient energy into a low impact, snare noise and very bright upper band.
BANDS = ((35, 138), (180, 3600), (5000, 10400))
HOP = 110


def envelope(y, low, high):
    filt = signal.butter(3, (low, high), fs=SR, output="sos", btype="bandpass")
    # Carry filter state in blocks to keep memory bounded on long performances.
    width = HOP * 1000
    state = np.zeros((len(filt), 2))
    result = []
    for pos in range(0, len(y), width):
        band, state = signal.sosfilt(filt, y[pos : pos + width], zi=state)
        block = np.pad(band, (0, -len(band) % HOP)).reshape(-1, HOP)
        result.append(np.sqrt(np.mean(block**2, axis=1)))
    return np.concatenate(result)


def drums(y, isolated=False):
    if len(y) < HOP * 2 or np.max(abs(y)) < 1e-5:
        return []
    levels = np.array([envelope(y, *band) for band in BANDS])
    top = np.maximum(1e-6, np.percentile(levels, 99.7, axis=1))
    result = []
    for i, (pitch, name) in enumerate([(36, "kick"), (38, "snare"), (42, "closed hat")]):
        energy = levels[i]
        if top[i] < 0.002 * max(top):
            continue
        delta = np.maximum(0, energy - np.pad(energy, (4, 0))[:-4])
        envelope_flux = np.convolve(delta, [0.25, 0.5, 0.25], mode="same")
        peaks = (
            signal.find_peaks(
                np.r_[0, envelope_flux, 0], height=top[i] * (0.14 if isolated else 0.23), distance=11
            )[0]
            - 1
        )
        for k in peaks:
            prior = energy[max(0, k - 13) : max(0, k - 3)]
            section = levels[:, k : k + 8].max(axis=1)
            level = section[i]
            baseline = np.median(prior) if len(prior) else 0
            if level < max(1e-5, top[i] * 0.16, baseline * 1.85):
                continue
            strength = level / (section.sum() + 1e-8)
            tail = energy[k + 18 : k + 29]
            decay = float(np.median(tail) / level) if len(tail) else 0
            if not isolated and decay > (0.65 if i == 0 else 0.57):
                continue
            x = y[max(0, (k - 2) * HOP) : (k + 8) * HOP]
            spectrum = abs(np.fft.rfft(x * np.hanning(len(x)), 2048))
            # Kicks often sweep downward. A sustained bass fundamental or the
            # body of a snare should not generate a second instrument.
            local_pitch, local_name, voice = pitch, name, i + 1
            if i == 0:
                if np.argmax(spectrum[:24]) > 13 or strength < 0.16:
                    continue
                if not isolated:
                    later = y[(k + 6) * HOP : (k + 13) * HOP]
                    follow = abs(np.fft.rfft(later * np.hanning(len(later)), 2048))[:24]
                    peak = np.argmax(spectrum[:24])
                    if peak <= 1 or (
                        np.argmax(follow) >= peak - 1 and follow.max() > 0.5 * spectrum[peak]
                    ):
                        continue
            else:
                # Robust noise floor comparison rejects tonal peaks from the
                # simultaneous harmonic backing. Hats are high-pass dominated.
                high = float(np.median(spectrum[560:940]))
                mid = float(np.median(spectrum[50:165]))
                if i == 1:
                    if section[2] > 0.07 * level or mid < 0.025 * spectrum.max() or mid < 1e-5:
                        continue
                else:
                    if high < 0.002 * spectrum.max() or high < 1e-6:
                        continue
                    if mid > 0.55 * high:
                        local_pitch, local_name, voice = 38, "snare", 2
            when = max(0, (k - 2) * HOP / SR)
            confidence = min(
                0.92, 0.22 + 0.4 * strength + 0.19 * max(0, 1 - decay) + (0.09 if isolated else 0)
            )
            result.append(
                Hit(
                    when,
                    min(len(y) / SR, when + 0.085),
                    local_pitch,
                    "kit",
                    confidence,
                    int(np.clip(round(35 + 70 * level / top[i]), 20, 127)),
                    local_name,
                    voice=voice,
                )
            )
    return sorted(result, key=lambda h: h.start)
