import json

import numpy as np
import pytest
from scipy.io import wavfile

from analysis.accuracy.ensemble_corpus import diagnostics, evaluate, freeze
from analysis.accuracy.genre_cases import PROBES, SR, fixture
from server.ensemble import EnsembleNote, EnsembleScore, Measure
from server.profiles import tracks


def score():
    return EnsembleScore(
        profile="orchestra",
        tracks=tracks("orchestra"),
        bars=[
            Measure(
                notes=[EnsembleNote(track=t, pitch=64, start=0, duration=1) for t in ("vn1", "vn2")]
            )
        ],
    )


def manifest(tmp_path):
    src = score()
    (tmp_path / "ref.json").write_text(src.model_dump_json())
    src.title = "Estimated"
    (tmp_path / "est.json").write_text(src.model_dump_json())
    y, _ = fixture(PROBES["orchestra"])
    wavfile.write(tmp_path / "a.wav", SR, np.rint(y * 32768).astype("int16"))
    row = dict(
        work="w",
        session="one",
        recording="a",
        split="test",
        audio="a.wav",
        reference="ref.json",
        profile="orchestra",
        verified=True,
        estimates={"automatic": "est.json"},
    )
    m = dict(
        protocol="synthetic tests only",
        modes=["automatic", "roster", "assisted", "edited", "edition"],
        performances=[row],
    )
    path = tmp_path / "set.json"
    path.write_text(json.dumps(m))
    return path, m


def test_distinct_unisons_and_staff_order():
    p, q = score(), score()
    q.tracks.reverse()
    assert diagnostics(p, q)["passed"]
    q.bars[0].notes.pop()
    report = diagnostics(p, q)
    assert report["errors"]["omitted_attacks"] == 1
    assert report["scheduled_onsets_50ms"]["matched"] == 1
    assert not report["passed"]
    q.bars[0].notes[0].track = "va"
    assert diagnostics(p, q)["errors"]["recoverable_by_staff_only"] == 1
    q.bars[0].notes[0].track = "vn1"
    q.bars[0].notes[0].duration = 2
    assert diagnostics(p, q)["errors"]["recoverable_by_duration_only"] == 1


def test_spurious_staff_and_timing():
    p, q = score(), score()
    for i in range(1, 20):
        x = EnsembleNote(track="vn1", pitch=65 + i, start=i / 20, duration=0.1)
        for s in [p, q]:
            s.bars[0].notes.append(x)
    q.bars[0].notes.append(EnsembleNote(track="vc", pitch=45, start=0, duration=1))
    metrics = diagnostics(p, q)
    assert metrics["exact"]["f1"] > 0.9 and not metrics["passed"]
    assert metrics["errors"]["extra_attacks"] == 1
    q.bars[0].notes.pop()
    q.bars[0].notes[0].start = 0.07
    metrics = diagnostics(p, q)
    assert metrics["scheduled_onsets_50ms"]["f1"] == 1
    assert metrics["exact"]["f1"] < 1
    q.bars[0].meter = "3/4"
    assert not diagnostics(p, q)["passed"]


def test_missing_is_failure_and_no_small_sample_claim(tmp_path):
    path, _ = manifest(tmp_path)
    fingerprint = freeze(path)
    report = evaluate(path)
    assert report["fingerprint"] == fingerprint
    modes = report["modes"]
    assert modes["automatic"]["by_profile"]["orchestra"]["pass_rate"] == 1
    assert not modes["automatic"]["evaluated_profiles_pass"]
    assert modes["edition"]["by_profile"]["orchestra"]["mean_exact_f1"] == 0
    (tmp_path / "est.json").write_bytes((tmp_path / "ref.json").read_bytes())
    assert not evaluate(path)["modes"]["automatic"]["performances"][0]["passed"]
    (tmp_path / "a.wav").write_bytes(b"other")
    with pytest.raises(ValueError, match="changed"):
        evaluate(path)


@pytest.mark.parametrize("key", ["work", "session", "audio", "recording", "reference"])
def test_no_split_leak(tmp_path, key):
    path, m = manifest(tmp_path)
    first = m["performances"][0]
    other = dict(
        first,
        work="new",
        session="different",
        recording="b",
        split="train",
        audio="b.wav",
        reference="second.json",
    )
    (tmp_path / "b.wav").write_bytes(b"distinct input")
    s = score()
    s.bars[0].notes.pop()
    (tmp_path / "second.json").write_text(s.model_dump_json())
    other[key] = first[key]
    m["performances"].append(other)
    path.write_text(json.dumps(m))
    with pytest.raises(ValueError, match=key):
        freeze(path)


def test_mix_is_decoded_independently_in_memory(tmp_path):
    path, _ = manifest(tmp_path)
    freeze(path)
    (tmp_path / "est.json").unlink()
    mode = evaluate(path, transcribe=True)["modes"]["automatic"]
    result = mode["performances"][0]
    assert mode["source"] == "profile and mix"
    assert result["exact"]["estimated"] > 0 and not result["passed"]
    assert not (tmp_path / "est.json").exists()
