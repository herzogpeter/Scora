"""Keyboard realization controls, written spelling and performed attacks."""

import pytest
from pydantic import ValidationError

from server.continuo import harmony, keyboard_events, realized
from server.music import Bar, Note, Project, midi, realize
from server.music import harmony as legacy_harmony
from server.study import study


def phrase(bass="C3", figures=None, style="simple", key="C major", keyboard=None):
    names = bass.split()
    parts = [[Note(p="R", d=16)] for _ in range(3)]
    parts.append([Note(p=n, d=16 // len(names)) for n in names])
    b = Bar(parts=parts, figures=figures or {}, keyboard=keyboard or {})
    return Project(
        id="study",
        title="Continuo",
        key=key,
        meter="4/4",
        tuning=415,
        bpm=60,
        starts=[0, 4],
        duration=4,
        bars=[b],
        continuo_style=style,
    )


@pytest.mark.parametrize(
    ("bass", "figure", "key", "letters"),
    [
        ("A2", "7/#3", "D minor", {"C#", "E", "G"}),
        ("D3", "n3", "G major", {"F", "A"}),
        ("D3", "3", "G major", {"F#", "A"}),
        ("C3", "b5", "C major", {"E", "Gb"}),
        ("E3", "6", "C major", {"G", "C"}),
    ],
)
def test_default_preserves_spelling_and_legacy_notes(bass, figure, key, letters):
    p = phrase(bass, {0: figure}, key=key)
    assert harmony(p, 0) == [(0, 16, realize(bass, figure, key))]
    assert {n[:-1] for n in realized(p, 0)[0][2]} == letters


def test_edit_or_mute_does_not_modify_the_bass_or_figures():
    p = phrase("C3 D3", {0: "6", 6: "4", 8: "6"}, keyboard={2: ["Bb3", "C#5"], 4: [], 8: ["B3"]})
    before = p.model_dump()
    plan = realized(p, 0)
    assert [(t, d) for t, d, _ in plan] == [(0, 2), (2, 2), (4, 2), (6, 2), (8, 8)]
    assert [notes for _, _, notes in plan][1:3] == [["Bb3", "C#5"], []]
    assert plan[3][2] and plan[-1][2] == ["B3"]
    assert not any(4 <= t < 6 for t, _, _ in keyboard_events(p, 0))
    assert p.model_dump() == before
    assert realized(Project.model_validate_json(p.model_dump_json()), 0) == plan
    with pytest.raises(ValidationError):
        phrase(keyboard={16: ["F4"]})


def test_study_default_matches_every_legacy_keyboard_chord():
    p = study()
    for i, bar in enumerate(p.bars):
        sounded = [(t, d, notes) for t, d, notes in harmony(p, i) if notes]
        assert sounded == legacy_harmony(bar, p.key)


def test_distinct_styles_under_a_plain_bass():
    events = {
        s: keyboard_events(phrase(style=s), 0)
        for s in ["simple", "sparse", "full", "french", "italian"]
    }
    assert not events["simple"]
    assert len(events["sparse"]) == 1
    assert len(events["full"]) == 3 and all(t == 0 for t, _, _ in events["full"])
    assert 0 < events["french"][1][0] < events["italian"][1][0]
    assert (
        events["french"][-1][2] - events["french"][0][2]
        < events["italian"][-1][2] - events["italian"][0][2]
    )
    assert all(t + d == pytest.approx(16) for part in events.values() for t, d, _ in part)
    assert keyboard_events(phrase("R", style="full"), 0) == []


def test_unfigured_leading_bass_and_minor_dominant():
    p = phrase("B2 C3", style="full")
    assert {n[:-1] for n in realized(p, 0)[0][2]} == {"D", "G"}
    p = phrase("A2 D3", style="french", key="D minor")
    assert "C#" in {n[:-1] for n in realized(p, 0)[0][2]}
    p.bars[0].figures[0] = "n3"
    assert "C" in {n[:-1] for n in realized(p, 0)[0][2]}


def test_pressure_on_short_changes_and_study_register():
    p = phrase(style="italian", keyboard={0: ["C4", "E4", "G4", "C5", "E5", "G5"], 1: []})
    assert len(keyboard_events(p, 0)) == 6
    assert all(d > 0 and t + d == pytest.approx(1) for t, d, _ in keyboard_events(p, 0))
    p = study()
    for style in ("simple", "full", "sparse", "french", "italian"):
        p.continuo_style = style
        for i in range(len(p.bars)):
            plan = realized(p, i)
            assert sum(d for _, d, _ in plan) == p.ticks
            for _, _, chord in plan:
                assert all(53 <= midi(pitch) <= 88 for pitch in chord)


def test_written_stack_beats_texture_and_ninth_remains_compound():
    p = phrase("C3", {0: "6/5", 4: "7/5/3"}, style="sparse")
    assert [len(c) for _, _, c in realized(p, 0)] == [2, 3]
    p = phrase("C4", {0: "9"}, style="french")
    assert "D5" in realized(p, 0)[0][2]
    # A UI draft must never mutate cached generated voicings.
    realized(p, 0)[0][2].clear()
    assert "D5" in realized(p, 0)[0][2]
