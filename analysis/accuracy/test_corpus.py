import json

import pytest

from analysis.accuracy.corpus import evaluate, freeze, summarize
from server.study import study


def fixture(tmp_path):
    source = study()
    (tmp_path / "a.wav").write_bytes(b"fixture audio identity only")
    (tmp_path / "b.wav").write_bytes(b"second identity")
    (tmp_path / "reference.json").write_text(source.model_dump_json())
    row = dict(
        work="one",
        recording="take",
        split="test",
        audio="a.wav",
        verified=True,
        reference="reference.json",
        estimates={"automatic": "result.json", "assisted": "other.json"},
    )
    obj = dict(
        protocol="model one, fixed settings", modes=["assisted", "automatic"], performances=[row]
    )
    path = tmp_path / "manifest.json"
    path.write_text(json.dumps(obj))
    return path, obj


def test_modes_and_incomplete_outputs(tmp_path):
    path, _ = fixture(tmp_path)
    fingerprint = freeze(path)
    result = study()
    result.title = "Estimated"
    (tmp_path / "result.json").write_text(result.model_dump_json())
    report = evaluate(path)
    assert report["fingerprint"] == fingerprint
    modes = report["modes"]
    assert modes["automatic"]["notes"]["pass_rate"] == 1
    assert not modes["automatic"]["notes"]["meets_target"]
    assert modes["assisted"]["notes"]["pass_rate"] == 0
    assert modes["automatic"]["figures"] is None
    (tmp_path / "result.json").write_text("{")
    assert evaluate(path)["modes"]["automatic"]["notes"]["pass_rate"] == 0
    with pytest.raises(FileExistsError):
        freeze(path)


@pytest.mark.parametrize("changed", ["reference.json", "manifest.json", "a.wav"])
def test_immutable_inputs(tmp_path, changed):
    path, _ = fixture(tmp_path)
    freeze(path)
    file = tmp_path / changed
    file.write_bytes(file.read_bytes() + b" ")
    with pytest.raises(ValueError, match="changed"):
        evaluate(path)


@pytest.mark.parametrize(
    "updates,error",
    [
        ({"work": "ONE"}, "work spans"),
        ({"recording": "TAKE"}, "Repeated recording"),
        ({"audio": "a.wav"}, "Reused audio"),
        ({}, "reference spans"),
    ],
)
def test_split_leaks(tmp_path, updates, error):
    path, obj = fixture(tmp_path)
    row = dict(obj["performances"][0], work="another", recording="other", audio="b.wav", split="train")
    row.update(updates)
    obj["performances"].append(row)
    path.write_text(json.dumps(obj))
    with pytest.raises(ValueError, match=error):
        freeze(path)


def test_failed_staff_blocks_pass_and_figures_scored_independently(tmp_path):
    path, obj = fixture(tmp_path)
    obj["performances"][0]["figures_verified"] = True
    path.write_text(json.dumps(obj))
    freeze(path)
    result = study()
    for b in result.bars[:6]:
        for n in b.parts[2]:
            n.p = "R"
    (tmp_path / "result.json").write_text(result.model_dump_json())
    (tmp_path / "other.json").symlink_to(tmp_path / "reference.json")
    modes = evaluate(path)["modes"]
    received = modes["automatic"]["performances"][0]
    assert received["exact"]["precision"] >= 0.9 and received["exact"]["recall"] >= 0.9
    assert not received["passed"]
    assert modes["automatic"]["figures"]["pass_rate"] == 1
    assert modes["assisted"]["notes"]["passed"] == 0


def test_exact_bound_counts_a_work_once():
    rows = [dict(work=str(i), passed=True) for i in range(30)]
    s = summarize(rows, "passed")
    assert s["work_lower_95"] == pytest.approx(0.05 ** (1 / 30))
    assert s["meets_target"]
    rows.append(dict(work="0", passed=False))
    s = summarize(rows, "passed")
    assert s["works_passed"] == 29 and s["works"] == 30
    assert s["pass_rate"] > 0.9 and not s["meets_target"]
