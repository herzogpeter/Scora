"""Deterministic, in-memory acoustic exercises with sample-aligned labels.

Each seed generates independent scale motion, articulations and timbres.
These synthetic examples are suitable for training, never a release test set.
"""

import numpy as np

SR = 22050
SLOTS = 48


def _labels(rng):
    # A random tonal center and a diatonic third/fifth scaffold. The layers
    # have independent motion and rhythms, with an occasional silent entry.
    root = int(rng.integers(46, 52))
    scale = np.array([0, 2, 3, 5, 7, 8, 11] if rng.random() < 0.5 else [0, 2, 4, 5, 7, 9, 11])

    def pitch(degree):
        return root + 12 * (degree // 7) + scale[degree % 7]

    chord = rng.integers(-2, 4, SLOTS // 8)
    notes = np.zeros((SLOTS, 4), np.int16)
    attacks = np.zeros_like(notes)
    for staff, center in enumerate([15, 12, 9, 0]):
        start = 0
        while start < SLOTS:
            length = int(rng.choice([1, 2, 2, 4, 4, 8] if staff < 3 else [2, 4, 4, 8]))
            degree = int(chord[start // 8]) + center
            if staff < 3:
                degree += int(rng.choice([-2, -1, 0, 0, 0, 1, 2]))
            if rng.random() > 0.12:
                note = pitch(degree)
                if staff in (1, 2) and note < 55:
                    note = pitch(degree + 1)
                notes[start : start + length, staff] = note
                attacks[start, staff] = note
            start += length

    # Insert a compact neighboring-tone ornament, rearticulation and rest.
    offset = int(rng.choice([0, 8, 16, 24, 32, 40]))
    degree = int(rng.integers(13, 18))
    pattern = [0, 1, 0, 1] if rng.random() < 0.5 else [1, 0, -1, 0]
    phrase = [pitch(degree + step) for step in pattern]
    notes[offset : offset + 8, 0] = phrase + [phrase[-1]] * 2 + [0, 0]
    attacks[offset : offset + 8, 0] = phrase + [phrase[-1], 0, 0, 0]

    # The violin identities are independent of pitch ordering, including a
    # shared pitch and crossed exit. Keep the range above the open G string.
    offset = int(rng.choice([0, 8, 16, 24, 32, 40]))
    degree = int(rng.integers(9, 14))
    for j in range(5):
        pair = [pitch(degree + 2 - j), pitch(degree - 2 + j)]
        notes[offset + j, 1:3] = pair
        attacks[offset + j, 1:3] = pair
    # A replacement may have interrupted a sustain; retrigger at its exit.
    attacks[1:] = np.where(notes[1:] != notes[:-1], notes[1:], attacks[1:])
    return notes, attacks


def _tone(rng, n, staff, note, tuning):
    t = np.arange(n) / SR
    hz = tuning * 2 ** ((note - 69 + rng.normal(0, 0.055)) / 12)
    # Integrating instantaneous frequency keeps the vibrato phase continuous.
    depth = rng.uniform(0.004, 0.016) if staff == 0 else rng.uniform(0, 0.005)
    if staff == 4:
        depth = 0
    phase = np.cumsum(
        (2 * np.pi * hz / SR) * (1 + depth * np.sin(2 * np.pi * rng.uniform(4.6, 6.6) * t))
    )
    tone = np.zeros(n)
    slope = rng.uniform(0.8, 1.5)
    for h in range(1, min(11, int(10000 / hz) + 1)):
        strength = rng.uniform(0.75, 1.25) / h**slope
        if staff == 0:
            strength *= (
                1
                + 2 * np.exp(-(((hz * h - 850) / 250) ** 2))
                + 1.5 * np.exp(-(((hz * h - 2400) / 450) ** 2))
            )
        tone += strength * np.sin(h * phase + rng.uniform(-np.pi, np.pi))
    attack = rng.uniform(0.016, 0.055)
    if staff == 4:
        tone *= np.exp(-t * 7)
        attack = 0.003
    elif staff in (1, 2):
        tone += rng.normal(0, 0.022, n)
    env = np.minimum(1, t / attack) * np.minimum(1, (n / SR - t) / 0.025)
    return tone * env * rng.uniform(0.65, 1.1)


def render(seed: int):
    """Return mono mix, isolated voice, MIDI targets and attacks, edges, tuning.

    Audio is float32 at 22050 Hz. Labels are 48 x 4 int16 in soprano,
    violin I, violin II, bass order. Zero denotes silence or no new attack.
    The keyboard, room reflections and noise are nuisance signals.
    """
    rng = np.random.default_rng(seed)
    tuning = (392.0, 415.0, 430.0, 440.0)[seed % 4]
    notes, attacks = _labels(rng)
    ticks = 15 / rng.uniform(78, 125) * rng.uniform(0.95, 1.05, SLOTS)
    edges = np.rint(np.r_[0, np.cumsum(ticks)] * SR).astype(int)
    layers = np.zeros((5, edges[-1]))
    for staff in range(4):
        starts = np.flatnonzero(attacks[:, staff])
        for a, b in zip(starts, np.r_[starts[1:], SLOTS]):
            rest = np.flatnonzero(notes[a:b, staff] == 0)
            if len(rest):
                b = a + rest[0]
            i, j = edges[[a, b]]
            note = attacks[a, staff]
            layers[staff, i:j] = _tone(rng, j - i, staff, note, tuning)
            if staff == 3:
                for interval in (12, int(rng.choice([15, 16, 19]))):
                    layers[4, i:j] += _tone(rng, j - i, 4, note + interval, tuning)
    layers *= rng.uniform(0.7, 1.15, (5, 1)) * np.array([1.0, 0.75, 0.65, 1.0, 0.32])[:, None]
    for delay in rng.uniform(0.018, 0.09, 3):
        shift = round(delay * SR)
        layers[:, shift:] += rng.uniform(0.035, 0.12) * layers[:, :-shift]
    mixture = layers.sum(axis=0) + rng.normal(0, rng.uniform(0.001, 0.012), edges[-1])
    gain = 0.9 / np.max(np.abs(mixture))
    return (
        (mixture * gain).astype("float32"),
        (layers[0] * gain).astype("float32"),
        notes,
        attacks,
        edges / SR,
        tuning,
    )
