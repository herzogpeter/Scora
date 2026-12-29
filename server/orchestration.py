"""Playing evidence for ambiguous orchestral notes in the full mix."""

import numpy as np

from .audio import SR


def vibrato(y, hit, tuning):
    """Estimate sustained periodic pitch motion common to multiple partials.

    Track phase advances in 65 ms windows. Reject slow portamento, attacks,
    rapid tremolo without pitch change and independent nearby partials.
    Vibrato is weak evidence, never a prerequisite for playing a string part.
    """
    a = round((hit.start + 0.025) * SR)
    b = min(len(y), round((hit.end - 0.016) * SR), a + SR)
    freq = tuning * 2 ** ((hit.pitch - 69) / 12)
    if b - a < 0.29 * SR or freq < 90 or freq > 1800:
        return 0.0
    hop = round(SR * 0.012)
    width = round(SR * 0.065)
    windows = np.lib.stride_tricks.sliding_window_view(y[a:b], width)[::hop]
    partials = freq * np.arange(1, 5)
    basis = np.exp((-2j * np.pi / SR) * np.arange(width)[:, None] * partials)
    z = windows @ (np.hanning(width)[:, None] * basis)
    amp = np.abs(z)
    phase = z[1:] * z[:-1].conj() * np.exp(-2j * np.pi * hop / SR * partials)
    motion = np.angle(phase) * (1200 * SR / (2 * np.pi * hop * np.log(2) * partials))
    level = np.median(amp, axis=0)
    if level[0] < 1.0e-4 * width:
        return 0.0
    stable = np.percentile(amp, 20, axis=0) > 0.1 * level[0]
    motion -= motion.mean(axis=0)
    rms = motion.std(axis=0)
    if not 6 < rms[0] < 38:
        return 0.0
    agreement = (motion[:, 0] @ motion) / (len(motion) * rms[0] * (rms + 1e-6))
    consistent = stable & (agreement > 0.75) & (rms > 0.45 * rms[0]) & (rms < 1.8 * rms[0])
    if consistent.sum() < 2:
        return 0.0
    modulation = motion[:, consistent].mean(axis=1)
    time = np.arange(len(motion)) * hop / SR
    wave = np.exp(2j * np.pi * np.arange(4, 9.1, 0.5)[:, None] * time)
    strength = np.max(np.abs(wave @ modulation)) / (len(time) * modulation.std() + 1e-6)
    return float(np.clip((strength - 0.47) * 5, 0, 1) * np.clip((rms[0] - 6) / 5, 0, 1))


def coincident_partials(hits, y, tuning):
    """Filter quiet, nested overtones that follow a stronger line exactly.

    Leave octaves with separate attacks, a sustained tail, high confidence,
    or a changing amplitude ratio available for orchestral doubling.
    """
    active = []
    for h in sorted(hits, key=lambda h: (round(h.start / 0.05), h.pitch)):
        active = [m for m in active if m.end >= h.end - 0.04 or m.end >= h.start - 0.05]
        if h.confidence < 0.69 and any(
            h.pitch - m.pitch in {12, 19, 24, 28, 31, 34, 36}
            and m.confidence > h.confidence + 0.10
            and m.start <= h.start + 0.025
            and m.end >= h.end - 0.04
            and _tracks_partial(m, h, y, tuning)
            for m in active
        ):
            continue
        yield h
        active.append(h)


def _tracks_partial(low, high, y, tuning):
    start = max(0, round((high.start - 0.045) * SR))
    end = min(len(y), round(min(high.end + 0.045, high.start + 0.4) * SR))
    width = min(round(0.071 * SR), (end - start) // 2)
    if width < 768:
        return False
    f = tuning * 2 ** ((low.pitch - 69) / 12)
    k = round(2 ** ((high.pitch - low.pitch) / 12))
    if k * f > 0.48 * SR:
        return False
    times = np.linspace(start, end - width, 7).astype(int)
    frames = np.stack([y[t : t + width] for t in times])
    z = frames @ (
        np.hanning(width)[:, None] * np.exp((-2j * np.pi * f / SR) * np.outer(np.arange(width), [1, k]))
    )
    main, partial = np.abs(z).T
    valid = main > 0.18 * main.max()
    if valid.sum() < 4 or main.max() < width * 1e-4 or partial.max() > 0.42 * main.max():
        return False
    ratio = partial[valid] / main[valid]
    difference = np.angle(z[valid, 1]) - k * np.angle(z[valid, 0])
    return ratio.std() < 0.19 * ratio.mean() and abs(np.mean(np.exp(1j * difference))) > 0.94
