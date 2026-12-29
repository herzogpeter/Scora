"""Check the material and protocol, without optimizing a decoder on the probe."""

import json
from collections import Counter, defaultdict

import numpy as np

from analysis.accuracy import concert_probe as probe
from server import recognition
from server.ensemble import EnsembleNote, EnsembleScore, Measure
from server.profiles import tracks


def test_same_take_different_views():
    x, ref = probe.fixture()
    y, other = probe.fixture()
    assert np.array_equal(x, y) and ref == other
    assert x.shape == (18 * probe.SR, 2) and x.dtype == np.float32
    assert np.isfinite(x).all() and np.max(abs(x)) < 1
    assert np.std(x[:, 1] - x[:, 0]) > 0.005
    assert len(ref) == len(set(ref)) == 68
    roster = tracks("orchestra")
    assert tuple(t.id for t in roster) == probe.STAVES
    assert {s for _, _, _, s, _ in ref} == set(range(15))
    ticks = Counter((i, q) for i, q, *_ in ref)
    assert all(ticks[i, q] for i in range(len(probe.CASES)) for q in range(4))
    assert max(ticks.values()) == 15
    by_line = defaultdict(list)
    for i, q, p, s, d in ref:
        assert roster[s].low <= p <= roster[s].high
        assert 0 <= q < q + d <= 4
        by_line[i, s].append((q, q + d))
    for notes in by_line.values():
        line = sorted(notes)
        assert all(a[1] <= b[0] for a, b in zip(line, line[1:]))


def test_labels_have_different_spectral_shapes_even_in_mono():
    shapes = []
    for name in probe.STAVES:
        x = probe.burst(probe.Pulse(name, 60, 0, 1), 8192, np.random.default_rng(1))
        fft = np.abs(np.fft.rfft(x * np.hanning(len(x))))
        shapes.append(fft / np.linalg.norm(fft))
    for i, shape in enumerate(shapes):
        assert all(not np.allclose(shape, another) for another in shapes[:i])


def test_decoder_sees_only_mix_profile_and_clock(monkeypatch):
    stereo, ref = probe.fixture()
    calls = []

    def fake(y, profile, **kwargs):
        assert profile == "orchestra"
        assert set(kwargs) == {"stereo", "bpm", "tuning", "meter", "subdivision", "align"}
        assert np.array_equal(y, stereo.mean(axis=1))
        if kwargs["stereo"] is not None:
            assert np.array_equal(kwargs["stereo"], stereo)
        calls.append((kwargs["stereo"] is not None, kwargs["align"], kwargs["bpm"]))
        roster = tracks("orchestra")
        bars = [Measure(start=i * 2, end=(i + 1) * 2, bpm=120) for i in range(len(probe.CASES))]
        for i, q, p, s, d in ref:
            bars[i].notes.append(EnsembleNote(start=q, pitch=p, track=roster[s].id, duration=d))
        return EnsembleScore(tracks=roster, bars=bars)

    monkeypatch.setattr(recognition, "decode", fake)
    results = probe.run()
    assert calls == [(False, False, 120), (True, False, 120), (True, True, 0)]
    assert results["mono"]["input_sha256"] != results["stereo"]["input_sha256"]
    assert results["automatic"]["input_sha256"] == results["stereo"]["input_sha256"]
    for result in results.values():
        assert result["exact"]["matched"] == result["section_exact"]["matched"] == len(ref)
        assert result["doubled_with_staff"]["matched"] == 8
        assert result["ideal_staff"]["f1"] == 1


def test_production_metrics_are_json_and_keep_every_reference_note():
    results = probe.run()
    json.dumps(results, allow_nan=False)
    for result in results.values():
        assert result["exact"]["reference"] == 68
        assert result["doubled_with_staff"]["reference"] == 8
        assert sum(x["reference"] for x in result["by_section"].values()) == 68
        assert sum(x["estimated"] for x in result["by_staff"].values()) == result["exact"]["estimated"]
        assert result["exact"]["matched"] <= result["section_exact"]["matched"]
        assert result["section_exact"]["matched"] <= result["ideal_staff"]["matched"]
        assert result["ideal_staff"]["matched"] <= result["onset_without_part"]["matched"]
