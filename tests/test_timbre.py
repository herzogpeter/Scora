from dataclasses import replace

import numpy as np
import pytest

from server.audio import SR
from server.performance import Hit
from server.timbre import N_FEATURES, features

T = np.arange(SR, dtype=np.float64) / SR
BASE = Hit(0, 1, 69, "", 0.55)


def sine(f):
    return np.sin(2 * np.pi * f * T)


def test_spectrum_is_pitch_conditioned_in_a_mixture():
    x = sine(440) + 0.5 * sine(880) + sine(220) + 0.45 * sine(660)
    high = features(x, BASE)
    low = features(x, replace(BASE, pitch=57))
    assert high[1] > high[2]
    assert low[2] > high[2]
    assert low[50] < high[50]
    assert low.shape == high.shape == (N_FEATURES,)
    assert low.dtype == np.float32


def test_gain_phase_label_and_context_invariance():
    x = sine(440) + 0.5 * sine(1320)
    base = features(x, BASE)
    assert np.allclose(features(-x * 0.001, BASE), base, atol=0.0003)
    shifted = replace(
        BASE, start=1, end=2, track="violin", confidence=0.99, voice=3, technique="tremolo"
    )
    assert np.allclose(features(np.concatenate([sine(993), x, sine(615)]), shifted), base)


def test_rapid_transients_and_slow_sustain_are_distinguishable():
    x = sine(440)
    struck = features(x * np.exp(-12 * T), BASE)
    sustained = features(x, BASE)
    bowed = features(x * np.minimum(1, 12 * T), BASE)
    assert struck[41] < sustained[41]
    assert struck[28] > sustained[28]
    assert bowed[42] < sustained[42]
    assert bowed[45] > bowed[42]


def test_tuning_drift_and_vibrato():
    shifted = features(sine(444), BASE)
    centered = features(sine(444), BASE, 444)
    assert abs(shifted[60]) > abs(centered[60])
    theta = 2 * np.pi * 440 * T + 1.1 * np.sin(2 * np.pi * 4.7 * T)
    vibrato = features(np.sin(theta), BASE)
    assert vibrato[61] > centered[61] + 0.02
    assert vibrato[62] > centered[62] + 0.02


@pytest.mark.parametrize("size", [0, 23, 32, 170, 1024, 4000])
@pytest.mark.parametrize("pitch", [0, 36, 96, 127])
def test_finite_extreme_pitches_and_short_attacks(size, pitch):
    h = replace(BASE, pitch=pitch, start=-0.015)
    x = np.random.default_rng(91).normal(size=size).astype(np.float32)
    assert np.isfinite(features(x, h, 550)).all()
    assert not np.any(features(np.zeros_like(x), h))
