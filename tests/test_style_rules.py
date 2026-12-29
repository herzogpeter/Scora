import pytest

from server.ensemble import EnsembleNote, EnsembleScore, Measure, Symbol
from server.profiles import tracks
from server.style_rules import assess


def n(part, pitch, start=0, **fields):
    return EnsembleNote(track=part, pitch=pitch, start=start, duration=1, **fields)


def example(profile, notes, chord=None):
    bar = Measure(notes=notes, chords=[Symbol(start=0, symbol=chord)] if chord else [])
    return EnsembleScore(profile=profile, tracks=tracks(profile), bars=[bar])


def test_unavailable_and_notation_acceptance():
    assert assess(example("general", []))["notation"] is None
    p = example("general", [n("line", 60, tie=True), n("line", 60)])
    result = assess(p)
    assert result["style"] is None and result["notation"] == 0
    assert len(result["findings"]) == 2
    p.accepted = [f["id"] for f in result["findings"]]
    assert assess(p)["notation"] == 100 and assess(p)["findings"] == result["findings"]
    p.bars[0].notes[0].pitch = 61
    assert assess(p)["notation"] == 0


def test_boundary_tie_needs_matching_part_voice_pitch_and_cents():
    p = example("general", [n("line", 60, 3, tie=True)])
    p.bars.append(Measure(start=2, end=4, notes=[n("line", 60)]))
    assert not assess(p)["findings"]
    p.bars[1].notes[0].voice = 2
    assert assess(p)["notation"] == 50


@pytest.mark.parametrize(
    "profile,notes,symbol,expected",
    [
        ("solo", [n("solo", 60), n("solo", 75, 1)], None, "Wide solo leap"),
        ("piano", [n("rh", 60), n("rh", 74)], None, "Wide keyboard span"),
        ("romantic", [n("lh", 37), n("lh", 50)], None, "Wide keyboard span"),
        (
            "satb",
            [n("s", 67), n("a", 60), n("s", 69, 1), n("a", 62, 1)],
            None,
            "Parallel perfect intervals",
        ),
        (
            "renaissance",
            [n("s", 67), n("a", 60), n("s", 69, 1), n("a", 62, 1)],
            None,
            "Parallel perfect intervals",
        ),
        ("chamber", [n("vn1", p) for p in range(60, 65)], None, "Check string division"),
        ("orchestra", [n("fl", 65), n("fl", 69)], None, "Multiple pitches on one line"),
        ("pop", [n("bass", 36)], "C/E", "Slash bass mismatch"),
        ("jazz", [n("keys", p) for p in [60, 62, 67]], "Cmaj7", "Check guide tones"),
        (
            "rock",
            [n("eg", 64, string=1, fret=0), n("eg", 65, 0.5, string=1, fret=1)],
            None,
            "String already occupied",
        ),
        (
            "folk",
            [n("gtr", 64, string=1, fret=0), n("gtr", 65, 0.5, string=1, fret=1)],
            None,
            "String already occupied",
        ),
        ("electronic", [n("kit", 36), n("kit", 36, 0.01)], None, "Very close drum triggers"),
    ],
)
def test_profile_prompts(profile, notes, symbol, expected):
    p = example(profile, notes, symbol)
    result = assess(p)
    flag = next(f for f in result["findings"] if f["title"] == expected)
    assert flag["source"] and flag["reason"] and flag["fix"] and flag["track"] and flag["note"]
    assert flag["bar"] == 1 and flag["category"] == "style" and result["style"] < 100
    p.accepted = [flag["id"]]
    assert assess(p)["style"] == 100


def test_deliberate_choices():
    for p in [
        example("piano", [n("rh", 60, technique="rolled"), n("rh", 74)]),
        example("jazz", [n("keys", p) for p in [60, 64, 67]], "Cmaj7"),
        example("pop", [n("bass", 39)], "Cm/Eb"),
        example("rock", [n("lead", 67), n("bass", 48), n("lead", 69, 1), n("bass", 50, 1)]),
        example("orchestra", [n("fl", 65), n("fl", 69, voice=2)]),
    ]:
        assert assess(p)["findings"] == []


def test_declared_range_and_tab_checks():
    p = example("rock", [n("eg", 39)])
    assert {f["title"] for f in assess(p)["findings"]} == {
        "Outside configured range",
        "Missing string position",
    }
