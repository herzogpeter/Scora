"""Short independent progressions test contextual hypotheses and provenance."""

import pytest

from server.figure_context import describe, populate
from server.music import Bar, Note, Project, contextual_suggestions, suggested
from server.rules import evaluate


def bar(bass, soprano, one="R", two="R"):
    def part(text):
        words = text.split()
        return [Note(p=p, d=16 // len(words)) for p in words]

    return Bar(parts=[part(t) for t in (soprano, one, two, bass)])


def score(bars):
    return Project(
        id="study",
        title="Evidence",
        key="C major",
        meter="4/4",
        bpm=60,
        tuning=415,
        starts=[4 * i for i in range(len(bars) + 1)],
        duration=4 * len(bars),
        bars=bars,
    )


@pytest.mark.parametrize(
    "prior,voice,expected",
    [
        ("F3", "F4 E4", {0: "4", 8: "3"}),
        ("B2", "B4 A4", {0: "7", 8: "6"}),
        ("G2", "D4 C4", {0: "9", 8: "8"}),
    ],
)
def test_prepared_suspension_across_barline(prior, voice, expected):
    bars = [bar(prior, voice.split()[0]), bar("C3", voice)]
    assert contextual_suggestions(bars, "C major", 1) == expected
    assert [r["kind"] for r in describe(bars, "C major", 1)] == ["suspension", "resolution"]
    assert describe(bars[1:], "C major", 0)[0]["kind"] != "suspension"


def test_bass_continuation_marks_ninth_resolution_across_barline():
    bars = [bar("C3", "D4"), bar("C3", "C4")]
    assert contextual_suggestions(bars, "C major", 1) == {0: "8"}


def test_weak_passing_bass_can_be_left_unmarked():
    b = bar("C3 D3 E3 E3 F3 F3 G3 G3", "F4")
    events = describe([b], "C major", 0)
    assert events[1]["kind"] == "passing-bass"
    assert "3" in events[1]["alternatives"]
    assert 2 not in contextual_suggestions([b], "C major", 0)


def test_passing_fourth_removed_but_available_for_inspection():
    b = bar("A2 C3 C3 C3 C3 C3 C3 C3", "E4 F4 G4 G4 G4 G4 G4 G4", "G4")
    mark = describe([b], "C major", 0)[1]
    assert mark["kind"] == "passing-tone"
    assert mark["figure"] == "5" and "5/4" in mark["alternatives"]


@pytest.mark.parametrize(
    "key,bass,tonic,expected",
    [
        ("D minor", "A2", "D3", "#3"),
        ("C minor", "G2", "C3", "n3"),
        ("C major", "B2", "C3", "6"),
    ],
)
def test_cadential_defaults_are_only_alternatives(key, bass, tonic, expected):
    bars = [bar(bass, "R"), bar(tonic, "R")]
    assert expected in describe(bars, key, 0)[0]["alternatives"]
    populate(bars, key)
    assert not bars[0].figures


def test_cadential_six_four_and_literal_interval_stack():
    bars = [bar("G2", "C4 B3", "E4 D4"), bar("C3", "C4")]
    assert contextual_suggestions(bars, "C major", 0) == {0: "6/4", 8: "5/3"}
    mark = describe([bar("C3", "E4", "A4")], "C major", 0)[0]
    assert mark["figure"] == "6" and "6/3" in mark["alternatives"]


def test_population_never_overwrites_supplied_or_deliberately_empty_figures():
    bars = [bar("C3", "E4") for _ in range(4)]
    bars[0].figures = {4: "b3"}
    bars[1].figures_edited = True
    bars[2].source_measure = 7
    populate(bars, "C major")
    assert [b.figures for b in bars] == [{4: "b3"}, {}, {}, {0: "3"}]


def test_inferred_figures_do_not_create_independent_credit():
    b = bar("C3", "E4")
    b.figures = suggested(b, "C major")
    p = score([b])
    report = evaluate(p)
    assert report["figure_basis"] == "derived"
    assert report["metrics"]["Figured bass"] is None
    assert report["suggestions"] == [{0: "3"}]
    assert report["figure_context"][0][0]["kind"] == "bass"
    p.bars[0].figures_edited = True
    assert evaluate(p)["figure_basis"] == "edited"
