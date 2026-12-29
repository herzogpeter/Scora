"""Small phase experiments independent of the orchestral evaluation fixtures."""

import numpy as np
import pytest

from server.audio import SR
from server.orchestration import coincident_partials, vibrato
from server.performance import Hit


def tone(rate=0, depth=0, freq=220, harmonics=3):
    time = np.arange(SR) / SR
    pitch = freq * 2 ** (depth * np.sin(2 * np.pi * rate * time) / 1200)
    phase = np.cumsum(pitch * 2 * np.pi / SR)
    return sum((0.3 / n**1.6) * np.sin(n * phase) for n in range(1, harmonics + 1))


@pytest.mark.parametrize("f", [415, 440])
def test_vibrato_requires_periodic_coherent_motion(f):
    hit = Hit(0, 1, 57, "vn1", 0.6)
    assert vibrato(tone(6, 22, f / 2), hit, f) > 0.6
    assert vibrato(tone(6, 22, f / 2, 1), hit, f) == 0
    assert vibrato(tone(0, 0, f / 2), hit, f) == 0
    assert vibrato(tone(1, 22, f / 2), hit, f) == 0
    assert (
        vibrato(tone(freq=f / 2) * (1 + 0.4 * np.sin(2 * np.pi * 6 * np.arange(SR) / SR)), hit, f) == 0
    )


def test_strong_independent_octave_and_extended_release_are_preserved():
    a = Hit(0.1, 0.78, 57, "vc", 0.92)
    b = Hit(0.1, 0.78, 69, "vn1", 0.48)
    assert list(coincident_partials([b, a], tone(), 440)) == [a]
    assert list(coincident_partials([a, b], tone() + tone(freq=441.7), 440)) == [a, b]
    b.end = 0.93
    assert list(coincident_partials([a, b], tone(), 440)) == [a, b]
    b.end = a.end
    b.confidence = 0.85
    assert list(coincident_partials([a, b], tone(), 440)) == [a, b]
