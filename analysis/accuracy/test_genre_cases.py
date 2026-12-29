"""Check signal labels, metric denominators and the production decoder boundary."""

import json

import numpy as np
import pytest

from analysis.accuracy import genre_cases as cases
from server.ensemble import EnsembleNote, EnsembleScore, Measure
from server.profiles import tracks


@pytest.mark.parametrize("name,count", [("solo", 11), ("piano", 22)])
def test_fixture_independent_and_reproducible(name, count):
    probe = cases.PROBES[name]
    y, ref = cases.fixture(probe)
    second, again = cases.fixture(probe)
    assert y.dtype == np.float32 and y.shape == (len(probe.cases) * 2 * cases.SR,)
    assert np.array_equal(y, second) and ref == again and len(ref) == count
    assert np.isfinite(y).all() and 0 < np.max(np.abs(y)) < 1
    occupied = np.zeros(len(y), bool)
    for i, start, _, _, d in ref:
        a, b = [round((4 * i + t) * cases.SR / 2) for t in (start, start + d)]
        assert np.any(y[a:b])
        occupied[a:b] = True
    assert not np.any(y[~occupied])


def test_per_profile_scoring_accounts_for_unmatched_notes():
    probe = cases.PROBES["piano"]

    def decode(y, profile, **settings):
        assert profile == "piano" and settings == dict(bpm=120, meter="4/4", tuning=440, subdivision=4)
        assert y.ndim == 1 and y.dtype == np.float32
        bars = [Measure(start=2 * i, end=2 * i + 2) for i in range(len(probe.cases) + 1)]
        # The first low dyad is localized, but one pitch is on the wrong
        # staff. A spurious extra bar must still count against precision.
        bars[0].notes = [
            EnsembleNote(pitch=36, track="lh", start=1, duration=2),
            EnsembleNote(pitch=43, track="rh", start=1, duration=2),
        ]
        bars[-1].notes = [EnsembleNote(pitch=71, track="rh", start=1, duration=1)]
        return EnsembleScore(tracks=tracks(profile), bars=bars)

    result = cases.measure("piano", probe, decode)
    assert result["onset_without_part"]["matched"] == 2
    assert result["onset_with_part"]["matched"] == 1
    assert result["exact"] == dict(
        matched=1, reference=22, estimated=3, precision=1 / 3, recall=1 / 22, f1=2 / 25
    )
    assert result["by_case"]["low dyad"]["exact"]["f1"] == 0.5
    assert result["by_staff"]["lh"]["matched"] == 1
    assert result["by_staff"]["rh"]["estimated"] == 2
    assert result["estimated_bars"] > result["expected_bars"]


def test_profile_probes_run_production_decoder():
    result = cases.run(4)
    assert set(result) == {"solo", "piano"}
    json.dumps(result, allow_nan=False)
    for name, values in result.items():
        exact = values["exact"]
        assert exact["reference"] == sum(len(c) for c in cases.PROBES[name].cases.values())
        assert exact["estimated"] > 0
        assert (
            0
            <= exact["matched"]
            <= values["onset_with_part"]["matched"]
            <= values["onset_without_part"]["matched"]
        )
        assert sum(r["estimated"] for r in values["by_staff"].values()) == exact["estimated"]
