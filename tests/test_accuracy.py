"""Independent reference matching, using synthetic in-memory events."""

import json

import pytest

from server.accuracy import compare, summary
from server.music import Bar, Note, Project
from server.study import study


def clip(voices=("R", "R", "R", "R"), figures=None):
    return Project(
        id="study",
        title="Synthetic events",
        key="C major",
        meter="2/4",
        bpm=120,
        tuning=440,
        bars=[Bar(parts=[[Note(p=p, d=8)] for p in voices], figures=figures or {})],
        starts=[0, 1],
        duration=1,
    )


def test_study_identity_and_missing_last_bar():
    p = study()
    before = p.model_dump_json()
    report = compare(p, p)
    assert json.loads(json.dumps(report, allow_nan=False)) == report
    assert report["exact"]["matched"] == 384
    assert report["exact"]["f1"] == report["acoustic"]["f1"] == 1
    assert p.model_dump_json() == before
    short = p.model_copy(update={"bars": p.bars[:-1], "starts": p.starts[:-1]})
    result = compare(short, p)
    assert result["exact"]["recall"] == 380 / 384
    assert result["coverage"]["shared_bars"] == 23
    assert len(result["examples"]) == 4
    assert all(x["kind"] == "missing" and x["bar"] == 24 for x in result["examples"])


def test_unison_and_staff_exchange():
    p = clip(("R", "F4", "F4", "R"))
    q = clip(("R", "F4", "R", "R"))
    report = compare(q, p)
    assert report["exact"]["f1"] == 2 / 3
    assert report["macro_f1"] == 0.5
    assert report["by_staff"]["Violin II"]["f1"] == 0
    assert report["by_staff"]["Soprano"]["f1"] is None
    assert report["acoustic"]["matched"] == 1
    swap = clip(("R", "R", "F4", "R"))
    assert compare(q, swap)["exact"]["matched"] == 0


def test_written_onset_vs_repeated_attacks_and_time_warp():
    p = clip(("R", "R", "R", "D3"))
    q = p.model_copy(deep=True)
    q.bars[0].parts[3] = [Note(p="D3", d=4), Note(p="D3", d=4)]
    result = compare(q, p)
    assert result["onset"]["matched"] == 1 and result["exact"]["matched"] == 0
    assert result["acoustic_onset"]["matched"] == 1 and result["acoustic"]["matched"] == 0
    q = p.model_copy(update={"starts": [0.05, 1.2]})
    assert compare(q, p)["acoustic"]["matched"] == 1
    q.starts[1] = 1.201
    assert compare(q, p)["acoustic"]["matched"] == 0
    q.starts = [0.051, 1.0]
    assert compare(q, p)["acoustic_onset"]["matched"] == 0
    assert compare(q, p)["exact"]["matched"] == 1


def test_acoustic_follows_pulses_shifts_and_tuning():
    p = clip()
    p.bars[0].parts[0] = [Note(p="R", d=4), Note(p="C5", d=4)]
    q = p.model_copy(deep=True)
    q.bars[0].pulse = [0.58]
    assert compare(q, p)["acoustic"]["matched"] == 0
    q.bars[0].parts[0][1].shift = -0.4
    assert compare(q, p)["acoustic"]["matched"] == 1
    q.tuning = 415
    report = compare(q, p)
    assert report["acoustic"]["matched"] == 0 and report["exact"]["matched"] == 1


def test_empty_and_confidence_coverage():
    p = clip()
    assert compare(p, p)["macro_f1"] is None and summary(p)["coverage"] is None
    p.bars[0].parts[0] = [
        Note(p="F4", d=2, confidence=0.4),
        Note(p="F4", d=2, confidence=0.65),
        Note(p="R", d=2, confidence=0.4),
        Note(p="E4", d=2, confidence=0.1, locked=True),
    ]
    r = summary(p)
    assert (r["low"], r["pinned"], r["scored"], r["notes"], r["uncertain_bars"]) == (1, 1, 2, 3, 1)
    assert r["mean_confidence"] == pytest.approx(0.525)
    assert r["coverage"] == 2 / 3


@pytest.mark.parametrize(
    ("a", "b", "match"),
    [
        ("6", "6/3", 1),
        ("#", "5/#3", 1),
        ("7", "3/5/7", 1),
        ("4/2", "6/4/2", 1),
        ("6/4", "6", 0),
        ("6", "#6", 0),
        ("7/3", "7/b3", 0),
        ("9", "2", 0),
    ],
)
def test_independent_figures(a, b, match):
    p = clip(("R", "R", "R", "C3"), {0: a})
    q = clip(("R", "R", "R", "C3"), {0: b})
    r = compare(p, q)["figures"]
    assert r["literal"]["matched"] == 0 and r["normalized"]["f1"] == match
    q.bars[0].figures = {}
    assert compare(p, q)["figures"]["normalized"]["f1"] is None


def test_written_triplets_are_not_straight_rhythm_with_playback_shifts():
    triplets = clip(figures={1: "6", 3: "5"})
    triplets.bars[0].parts[3] = [
        Note(p="C3", d=1, triplet=1),
        Note(p="D3", d=2, triplet=2, shift=1 / 3),
        Note(p="E3", d=1, triplet=3, shift=-1 / 3),
        Note(p="R", d=4),
    ]
    straight = triplets.model_copy(deep=True)
    for n in straight.bars[0].parts[3]:
        n.triplet = 0
    r = compare(straight, triplets)
    assert r["exact"]["matched"] == 0 and r["onset"]["matched"] == 1
    assert r["figures"]["literal"]["matched"] == 0
    assert r["acoustic"]["matched"] == 3
    assert [e["tick"] for e in r["examples"] if e["kind"] == "missing"] == [0, 4 / 3, 8 / 3]
    assert json.loads(json.dumps(r)) == r
    assert compare(triplets, triplets)["exact"]["f1"] == 1


def test_calibration_separates_attack_duration_and_staff():
    p = clip(("C5", "D5", "E5", "F3"))
    q = clip(("C5", "E5", "D5", "G3"))
    for part in p.bars[0].parts:
        part[0].confidence = 0.8
    q.bars[0].parts[0] = [Note(p="C5", d=4), Note(p="R", d=4)]
    stats = compare(p, q)["calibration"]
    assert (stats["missed"], stats["extra"], stats["scored"]) == (1, 1, 4)
    row = stats["bins"][3]
    assert row["count"] == 4 and row["mean_confidence"] == pytest.approx(0.8)
    assert (row["pitch_attack"], row["duration"], row["staff"], row["exact"]) == (3, 2, 1, 0)
    assert stats["bins"][4]["mean_confidence"] is None


def test_calibration_unisons_use_each_attack_once_before_exclusions():
    p = clip(("F4", "F4", "F4", "R"))
    q = clip(("R", "F4", "R", "R"))
    p.bars[0].parts[0][0].confidence = 1
    p.bars[0].parts[1][0].confidence = 1
    p.bars[0].parts[1][0].locked = True
    stats = compare(p, q)["calibration"]
    assert stats["scored"] == 1 and stats["extra"] == 2
    assert stats["bins"][-1]["count"] == 1
    assert stats["bins"][-1]["pitch_attack"] == 0
    assert stats["missed"] == 0


def test_calibration_bounds_ties_and_missing_ranges():
    p = clip()
    p.bars[0].parts[0] = [Note(p="C5", d=1, confidence=c) for c in (0, 0.5, 0.65, 0.8, 0.9, 1, 1, 1)]
    p.bars[0].parts[0][-2].tie = True
    q = p.model_copy(deep=True)
    q.bars.append(q.bars[0].model_copy(deep=True))
    q.starts.append(2)
    q.duration = 2
    data = compare(p, q)
    stats = data["calibration"]
    assert stats["shared_bars"] == 1 and stats["missed"] == 0
    assert data["exact"]["reference"] == 14
    assert [r["exact"] for r in stats["bins"]] == [1, 1, 1, 1, 3]
    p.bars[0].parts[0][-1].locked = True
    assert compare(p, q)["calibration"]["scored"] == 6
    assert compare(p, clip())["calibration"] is None
    assert compare(p, study())["calibration"] is None
    assert compare(clip(), p)["calibration"]["missed"] == 7


def test_separate_spelling_sync_and_ornament_diagnostics():
    p = clip(("C#4", "C#4", "R", "R"))
    ref = p.model_copy(deep=True)
    ref.bars[0].parts[0][0].p = "Db4"
    ref.bars[0].parts[0][0].ornament = "trill"
    p.starts[0] = 0.2
    result = compare(p, ref)
    assert result["exact"]["f1"] == 1
    other = result["diagnostics"]
    assert other["spelling"]["f1"] == 0.5
    assert other["timing"]["within_100ms"] == 1
    assert other["unison_attacks"]["f1"] == 1
    assert other["ornaments"]["recall"] == 0
