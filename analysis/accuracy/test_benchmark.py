"""Checks for measurement errors, independent of trained models."""

from analysis.accuracy.benchmark import compare, metrics
from server.music import Note
from server.study import study


def test_present_twice_needs_two_detections():
    score = compare([1, 1], [1])
    assert score["precision"] == 1 and score["recall"] == 0.5
    assert score["f1"] == 2 / 3
    assert compare([1], [1, 1])["precision"] == 0.5
    assert compare([1], [])["f1"] == 0


def test_study_matches_itself():
    bars = study().bars
    scores = metrics(bars, bars)
    assert scores["macro_f1"] == 1
    assert scores["exact"]["matched"] == scores["exact"]["reference"] == 384


def test_staff_swap_is_an_error_even_if_pitches_are_correct():
    p = study()
    q = p.model_copy(deep=True)
    for b in q.bars:
        b.parts[1], b.parts[2] = b.parts[2], b.parts[1]
    scores = metrics(p.bars, q.bars)
    assert scores["onset_without_part"]["f1"] == 1
    assert scores["onset_with_part"]["f1"] < 1
    assert scores["exact"]["f1"] < 1


def test_reattack_preserves_sounding_slots_but_changes_written_notes():
    p = study()
    q = p.model_copy(deep=True)
    note = q.bars[-1].parts[0][0]
    q.bars[-1].parts[0] = [Note(p=note.p, d=8), Note(p=note.p, d=8)]
    scores = metrics(p.bars, q.bars)
    assert scores["sounding_slots"]["f1"] == 1
    assert scores["onset_with_part"]["matched"] == 384
    assert scores["exact"]["matched"] == 383
    assert scores["exact"]["estimated"] == 385
