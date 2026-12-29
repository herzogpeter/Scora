"""Train-only analytic calibration signal contracts."""

import numpy as np
import pytest

from analysis.accuracy.instrument_training import COLORS, SR, _target, example
from server.profiles import INSTRUMENTS


@pytest.mark.parametrize("instrument", list(COLORS))
def test_reproducible_hit_and_calibration_variation(instrument):
    track = INSTRUMENTS[instrument]
    rng = np.random.default_rng(7555)
    repeat = np.random.default_rng(7555)
    pitches, lengths, levels = set(), set(), []
    for _ in range(12):
        y, hit = example(rng, instrument)
        z, other = example(repeat, instrument)
        assert hit == other and np.array_equal(y, z)
        assert y.dtype == np.float32 and y.ndim == 1 and np.isfinite(y).all()
        assert hit.track == instrument and track.low <= hit.pitch <= track.high
        assert 0 <= hit.start < hit.end < len(y) / SR
        direct = y[round(hit.start * SR) : round(hit.end * SR)]
        assert np.sqrt(np.mean(direct * direct)) > 0.001
        assert 0.18 < abs(y).max() < 0.92
        pitches.add(hit.pitch)
        lengths.add(len(direct))
        levels.append(abs(y).max())
    assert len(pitches) >= 4 and len(lengths) >= 10 and np.ptp(levels) > 0.08


@pytest.mark.parametrize("pair,pitch", [(("cl", "ob"), 68), (("hn", "tp"), 60), (("vn1", "va"), 69)])
def test_instrument_color_is_not_just_register(pair, pitch):
    spectra = []
    for instrument in pair:
        y = _target(np.random.default_rng(123), instrument, pitch, SR // 2)
        spectrum = abs(np.fft.rfft(np.hanning(len(y)) * y))
        spectra.append(spectrum / np.linalg.norm(spectrum))
    assert np.linalg.norm(spectra[0] - spectra[1]) > 0.07
