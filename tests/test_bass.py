import numpy as np
import pytest

from server.bass import bass_line
from server.strings import harmonic_evidence


def slots(values, count=1):
    matrix = np.zeros((count, 88), np.float32)
    for pitch, prob in values.items():
        matrix[:, pitch - 21] = prob
    return matrix


@pytest.mark.parametrize("low", [30, 34, 36, 39, 43, 48])
def test_weak_low_octave_cannot_steal_supported_pitch(low):
    inst = slots({low: 0.20, low + 12: 0.46}, 4)
    assert bass_line(inst) == [low + 12] * 4
    assert bass_line(inst, slots({low + 12: 1}, 4)) == [low + 12] * 4


@pytest.mark.parametrize("low", [34, 38, 43])
def test_fitted_harmonics_disambiguate_a_louder_second_partial(low):
    sr, tuning = 22050, 415
    t = np.arange(2 * sr) / sr
    f = tuning * 2 ** ((low - 69) / 12)
    y = sum(a * np.sin(2 * np.pi * t * h * f) for h, a in enumerate([0.18, 0.24, 0.12, 0.09], 1))
    spec = harmonic_evidence(y, np.linspace(0, 2, 9), tuning, sr)
    inst = slots({low: 0.23, low + 12: 0.54}, 8)
    assert bass_line(inst) == [low + 12] * 8
    assert bass_line(inst, spec) == [low] * 8


def test_silence_and_vocal_leakage_never_create_an_imagined_bass():
    assert bass_line(np.empty((0, 88))) == []
    assert bass_line(slots({}, 3), slots({38: 1, 50: 1}, 3)) == [None] * 3
    inst = slots({56: 0.87}, 3)
    assert bass_line(inst, vocal=[56, None, 56]) == [None, 56, None]
    inst[1, 56 - 21] = 0
    assert bass_line(inst) == [56, None, 56]


def test_octave_flicker_requires_new_attack_or_sustained_evidence():
    inst = slots({40: 0.72}, 5)
    inst[2] = slots({40: 0.24, 52: 0.54})[0]
    original = inst.copy()
    assert bass_line(inst) == [40] * 5
    ons = slots({}, 5)
    ons[2, 52 - 21] = 1
    assert bass_line(inst, ons=ons) == [40, 40, 52, 40, 40]
    np.testing.assert_array_equal(inst, original)
    inst[2:] = slots({40: 0.24, 52: 0.54}, 3)
    assert bass_line(inst) == [40, 40, 52, 52, 52]


def test_path_crosses_scratch_boundary_and_follows_a_stepwise_progression():
    inst = slots({43: 0.63}, 515)
    inst[512:514] = slots({45: 0.41, 57: 0.49}, 2)
    inst[514] = slots({47: 0.67})[0]
    assert bass_line(inst) == [43] * 512 + [45, 45, 47]


def test_inconsistent_inputs_rejected():
    with pytest.raises(ValueError, match="88"):
        bass_line(np.zeros((10, 3)))
    with pytest.raises(ValueError, match="onsets"):
        bass_line(slots({}), ons=slots({}, 2))
    with pytest.raises(ValueError, match="vocal"):
        bass_line(slots({}), vocal=[])
