"""Regression tests for the phase runner, with no dependency on installed model weights."""

import json
import sys
from types import SimpleNamespace

import pytest

from analysis.accuracy import mix_bench as bench


def test_staff_ceiling_does_not_repair_unknown_lengths_or_drop_unisons():
    ref = [(0, 0, 64, 1, 1), (0, 0, 64, 2, 2), (0, 0, 64, 3, 1)]
    est = [(0, 0, 64, 2, 1), (0, 0, 64, 1, 0.25)]
    r = bench.compare(ref, est)
    assert (r["missing"], r["extra"]) == (3, 2)
    assert r["exact"]["f1"] == 0
    assert r["ideal_staff"]["f1"] == 0.4
    assert r["onset_without_part"]["f1"] == 0.8


def test_auto_runs_with_timing_unset_and_keeps_failed_takes(monkeypatch):
    def fail(y, profile, **kwargs):
        assert profile == "solo"
        assert kwargs == dict(bench.genre_cases.CLOCK, bpm=0, align=True)
        raise RuntimeError("/private/recording")

    monkeypatch.setattr(bench.recognition, "decode", fail)
    probe = bench.genre_cases.PROBES["solo"]
    y, ref = bench.genre_cases.fixture(probe)
    item = bench.auto_measure("solo", probe, bench.genre_cases._checksum(y))
    assert item["missing"] == len(ref)
    assert item["exact"]["f1"] == item["ideal_staff"]["f1"] == 0
    assert item["error"] == "RuntimeError"
    assert "/private" not in json.dumps(item)
    with pytest.raises(ValueError, match="Different input"):
        bench.auto_measure("solo", probe, "changed")


def test_measurement_covers_every_probe_in_every_phase(monkeypatch, tmp_path):
    def legacy(n):
        assert n == 8
        return json.loads((bench.genre_bench.BASE / "genres/08.json").read_text())

    def simulated(name, probe, checksum):
        return {"exact": {"f1": 0.7}, "input_sha256": checksum}

    concert = {kind: {"exact": {"f1": 0.5}} for kind in ("mono", "stereo")}
    fake = SimpleNamespace(run=lambda: concert)
    monkeypatch.setitem(sys.modules, "analysis.accuracy.concert_probe", fake)
    monkeypatch.setattr(bench.genre_bench, "evaluate", legacy)
    monkeypatch.setattr(bench, "auto_measure", simulated)
    monkeypatch.setattr(bench, "OUT", tmp_path / "mixes")
    bank = SimpleNamespace(run=lambda: {"exact": {"f1": 0.2}})
    monkeypatch.setitem(sys.modules, "analysis.accuracy.bank_probe", bank)
    monkeypatch.setattr(bench, "section_trials", lambda bank: {"bank_checked": bank})
    monkeypatch.setattr(bench, "transposition_trials", lambda: {})
    monkeypatch.setitem(sys.modules, "analysis.accuracy.review_probe", SimpleNamespace(run=lambda: {}))
    monkeypatch.setitem(sys.modules, "analysis.accuracy.guide_probe", SimpleNamespace(run=lambda: {}))
    for phase in (1, 8):
        monkeypatch.setenv("SCORA_NATIVE_BANK", str(int(phase == 8)))
        bench.record(phase)
        report = json.loads((bench.OUT / f"{phase:02}.json").read_text())
        assert report["series"] == "0.3" and report["phase"] == phase
        assert report["auto"].keys() == report["genres"].keys() - {"orchestra_isolated"}
        assert len(report["auto"]) == 12
        assert report["concert"] == concert
        assert report.get("bank") == (bank.run() if phase == 8 else None)
        assert len(report["baroque"]["runs"]) == 8
    with pytest.raises(ValueError, match="phase"):
        bench.evaluate(0)


def test_new_model_bytes_enter_source_fingerprint(monkeypatch, tmp_path):
    monkeypatch.setattr(bench.genre_bench, "ROOT", tmp_path)
    path = tmp_path / "server" / "weights" / "orchestral.onnx"
    path.parent.mkdir(parents=True)
    hashes = []
    for blob in (b"a", b"b"):
        path.write_bytes(blob)
        code = {"files": {}}
        bench.augment_provenance(code)
        assert code["files"].keys() == {"server/weights/orchestral.onnx"}
        hashes.append(code["source_sha256"])
    assert hashes[0] != hashes[1]


def test_transpose_keeps_drum_mapping_and_timing():
    probe = bench.genre_cases.PROBES["rock"]
    shifted = bench.transpose(probe, 2)
    for key, events in probe.cases.items():
        for a, b in zip(events, shifted.cases[key], strict=True):
            assert b.pitch - a.pitch == (0 if a.staff == "kit" else 2)
            assert b._replace(pitch=a.pitch) == a
