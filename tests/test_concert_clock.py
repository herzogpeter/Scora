import numpy as np
import pytest

from server.audio import SR
from server.concert_clock import estimate_tuning, fit
from server.ensemble import Measure


def clicks(times, end):
    audio = np.zeros(round(end * SR), np.float32)
    for i, instant in enumerate(times):
        audio[round(instant * SR)] = 1 if i % 4 == 0 else 0.72
    return audio


@pytest.mark.parametrize("bpm", [68, 90, 104, 112, 138, 145])
def test_steady_beats_are_fitted_without_notation_drift(bpm):
    unit = 60 / bpm
    y = clicks(np.arange(16) * unit, 16 * unit)
    bars = fit(y, Measure(bpm=87), True, 0, True)
    assert len(bars) == 4
    assert bars[0].bpm == pytest.approx(bpm, abs=1)
    assert bars[-1].end == pytest.approx(len(y) / SR)
    for i, b in enumerate(bars):
        assert b.start == pytest.approx(4 * unit * i, abs=0.015)
        assert b.pulses == pytest.approx([0.25, 0.5, 0.75], abs=0.001)


@pytest.mark.parametrize("n", [2, 3, 4])
def test_subdivisions_do_not_move_downbeats(n):
    unit = 60 / 98
    y = clicks((np.arange(15 * n) + 1) * unit / n, 16 * unit)
    bars = fit(y, Measure(bpm=98), False, 0, True)
    assert len(bars) == 4
    assert bars[2].start == pytest.approx(8 * unit)


def test_rubato_and_hard_anchor_survive():
    y = clicks([0.54, 1.04, 1.56, 2.06, 2.56, 3.03, 3.53], 4)
    bars = fit(y, Measure(), False, 0, True)
    assert len(bars) == 2
    assert bars[0].end == pytest.approx(2.06, abs=0.022)
    assert bars[0].pulses[0] * bars[0].end == pytest.approx(0.54, abs=0.022)
    fixed = fit(y, Measure(), False, 0, True, (2, 1.96))
    assert fixed[1].start == fixed[0].end == 1.96
    assert fixed[-1].end == 4


@pytest.mark.parametrize("meter,beats", [("6/8", 6), ("5/4", 5), ("3/2", 3), ("1/4", 1)])
def test_anchor_infers_quarter_rate_and_fraction_count(meter, beats):
    bar = Measure(meter=meter)
    seconds = bar.quarters * 60 / 96
    y = clicks([], 0.25 + 3 * seconds)
    result = fit(y, bar, True, 0.25, True, (3, 0.25 + 2 * seconds))
    assert len(result) == 3
    assert result[2].start == 0.25 + 2 * seconds
    assert result[0].bpm == 96
    assert len(result[1].pulses) == beats - 1
    assert all(Measure.model_validate(b.model_dump()) for b in result)


def test_fixed_grid_and_reverb_tail():
    y = clicks(np.arange(16) * 0.5, 8.04)
    bars = fit(y, Measure(), False, 0, True)
    assert len(bars) == 4
    assert bars[-1].end == 8.04
    fixed = fit(y, Measure(), False, 0, False)
    assert len(fixed) == 5 and fixed[-1].end == 10 and not fixed[0].pulses
    partial = fit(clicks([], 8.35), Measure(), False, 0, True)
    assert partial[-2].end == 8 and partial[-1].end == pytest.approx(8.35, abs=1 / SR)


@pytest.mark.parametrize("anchor", [(1, 1), (4002, 2), (2, 0.03), (3, 5)])
def test_rejects_impossible_anchor(anchor):
    with pytest.raises(ValueError):
        fit(clicks([], 4), Measure(), True, 0, True, anchor)


@pytest.mark.parametrize("a4", [430, 432, 439.7, 440, 442, 446, 450])
def test_concert_pitch_estimate(a4):
    t = np.arange(2 * SR) / SR
    y = sum(np.sin(2 * np.pi * a4 * 2 ** (k / 12) * t) for k in [-12, 0, 4])
    assert estimate_tuning(y) == pytest.approx(a4, abs=0.12)


def test_no_tuning_evidence():
    assert estimate_tuning(np.zeros(SR)) == 440
    assert estimate_tuning(np.random.default_rng(1).normal(size=SR)) == 440
    assert estimate_tuning(np.zeros(5)) == 440
