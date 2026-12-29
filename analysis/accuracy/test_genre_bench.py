"""Measurement checks only. These tests never invoke the audio models."""

import json

import pytest

from analysis.accuracy import genre_bench as bench


def test_original_study_round_trip():
    result = bench.conversion()
    assert result["exact"]["matched"] == result["exact"]["reference"] == 384
    assert result["exact"]["f1"] == 1
    assert result["staves"] == 4 and result["bars"] == 24
    assert result["timing_preserved"]


def test_changed_duration_and_staff_are_distinct_errors():
    ref = [(0, 0.0, 60, 0, 1.0), (0, 0.0, 65, 1, 1.0)]
    swapped = [(0, 0.0, 60, 1, 1.0), (0, 0.0, 65, 0, 1.0)]
    result = bench.compare_events(ref, swapped)
    assert result["onset_without_part"]["f1"] == 1
    assert result["onset_with_part"]["f1"] == result["exact"]["f1"] == 0
    result = bench.compare_events(ref, [ref[0], (*ref[1][:-1], 0.5)])
    assert result["onset_with_part"]["f1"] == 1 and result["exact"]["f1"] == 0.5


def test_duplicates_missed_notes_and_microtonal_edits():
    note = (0, 0.0, 60, 0, 1.0)
    assert bench.compare_events([note], [note, note])["exact"]["precision"] == 0.5
    assert bench.compare_events([note, note], [note])["exact"]["recall"] == 0.5
    for bad in [(0, 0.0, 60.25, 0, 1.0), (1, 0.0, 60, 0, 1.0), (0, 0.5, 60, 0, 1.0)]:
        assert bench.compare_events([note], [bad])["exact"]["f1"] == 0


def test_input_guard_and_grid_coverage():
    record = json.loads((bench.BASE / "phases/00-baseline.json").read_text())
    bench.validate_study(record)
    with pytest.raises(ValueError, match="recording"):
        bench.validate_study(dict(record, input_sha256="other"))
    with pytest.raises(ValueError, match="eight"):
        bench.validate_study(dict(record, runs=record["runs"][:-1]))
    record["runs"][0]["exact"]["reference"] = 382
    with pytest.raises(ValueError, match="384"):
        bench.validate_study(record)


def test_measurement_runs_independently_per_phase(monkeypatch):
    frozen = json.loads((bench.BASE / "phases/00-baseline.json").read_text())
    calls = []
    monkeypatch.setattr(bench, "provenance", lambda: {})
    monkeypatch.setattr(bench.benchmark, "run", lambda: calls.append("run") or frozen)
    for phase in [1, 2, 3]:
        report = bench.evaluate(phase)
        assert report["phase"] == phase and report["genres"] == {}
        assert report["baroque"] == frozen
        assert report["conversion"]["exact"]["matched"] == 384
    assert len(calls) == 3
    with pytest.raises(ValueError):
        bench.evaluate(9)
