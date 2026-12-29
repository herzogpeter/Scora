import numpy as np
import pytest

from server.alignment import align, edges_for, fit_recording, tempo_candidates

SR = 8000


def clicks(times):
    y = np.zeros(round(times[-1] * SR), dtype="float32")
    y[np.rint(times[:-1] * SR).astype(int)] = 1
    return y


@pytest.mark.parametrize("bpm", [60, 90, 120, 144])
def test_candidates_and_steady_fit(bpm):
    times = np.arange(33) * 60 / bpm
    y = clicks(times)
    assert abs(tempo_candidates(y, SR)[0] - bpm) <= 1
    starts, pulses = fit_recording(y, SR, bpm, "4/4")
    np.testing.assert_allclose(edges_for(starts, pulses, 4), times, atol=0.02)


def test_tempo_ramp_with_pause_and_lead_in():
    gaps = np.linspace(0.4, 0.6, 16)
    gaps[7] = 2.2
    times = np.r_[0, np.cumsum(gaps)] + 0.5
    y = clicks(times)
    starts, pulses = fit_recording(y, SR, 120, "4/4")
    np.testing.assert_allclose(edges_for(starts, pulses, 4), times, atol=0.025)
    original = np.linspace(0.5, times[-1], 5)
    assert len(align(y, SR, original, 4)[0]) == len(original)


def test_compound_meter_hard_anchors_and_silence():
    y = np.zeros(SR * 7)
    assert tempo_candidates(y, SR) == [72]
    starts, pulses = fit_recording(y, SR, 120, "6/8", 0.25, (3, 4.0))
    np.testing.assert_allclose(starts, [0.25, 2.125, 4, 5.5, 7.0])
    assert all(len(row) == 5 for row in pulses)
    with pytest.raises(ValueError):
        fit_recording(y, SR, 120, "4/4", 1, (2, 0.9))


def test_short_final_bar_does_not_shift_earlier_beats():
    starts, _ = fit_recording(np.zeros(SR * 9), SR, 120, "4/4")
    np.testing.assert_allclose(starts, [0, 2, 4, 6, 8, 9])
