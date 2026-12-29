from io import BytesIO
from xml.etree.ElementTree import fromstring

import mido
import pytest
from pydantic import ValidationError

from server.exports import export_midi, lilypond, musicxml
from server.music import Bar, Note, Project
from server.ornaments import detect, performance


def phrase(notes):
    bar = Bar(parts=[notes] + [[Note(p="R", d=16)] for _ in range(3)])
    return Project(
        id="study",
        title="Ornament fixture",
        bars=[bar],
        starts=[0, 4],
        duration=4,
        key="G major",
        meter="4/4",
        bpm=60,
        tuning=415,
    )


@pytest.mark.parametrize(
    ("kind", "pitches", "durations"),
    [
        ("trill", "F#4 E4 F#4 E4", [1, 1, 1, 1]),
        ("turn", "F#4 E4 D4 E4", [1, 1, 1, 1]),
        ("mordent", "E4 D4 E4", [1, 1, 2]),
        ("appoggiatura", "D#4 E4", [1, 3]),
    ],
)
def test_candidates(kind, pitches, durations):
    run = [Note(p=p, d=d) for p, d in zip(pitches.split(), durations)]
    p = phrase([Note(p="R", d=4), *run, Note(p="R", d=8)])
    (hint,) = detect(p.bars[0])
    assert (hint["kind"], hint["part"], hint["index"], hint["count"]) == (kind, 0, 1, len(run))
    assert hint["reason"]


def test_rests_and_nonstandard_durations_are_not_folded():
    p = phrase(
        [
            Note(p="D4", d=1),
            Note(p="R", d=1),
            Note(p="E4", d=2),
            Note(p="F#4", d=1),
            Note(p="E4", d=3, ornament="trill"),
            Note(p="R", d=8),
        ]
    )
    assert not detect(p.bars[0])
    assert not detect(Bar(parts=[[Note(p="F#4", d=1), Note(p="E4", d=4)], [], [], []]))


def test_shift_and_style_control_playback_without_changing_meter():
    p = phrase([Note(p="E4", d=8, ornament="trill"), Note(p="G4", d=8, shift=-0.25)])
    p.bars[0].pulse = [0.20, 0.40, 0.70]
    p.ornament_style = "restrained"
    slow = performance(p, 0)
    p.ornament_style = "florid"
    fast = performance(p, 0)
    assert len(fast) > len(slow)
    assert [event[-1] for event in fast[:4]] == [66, 64, 66, 64]
    assert all(a[1] + a[2] == pytest.approx(b[1]) for a, b in zip(fast, fast[1:]))
    assert fast[-1] == (0, 7.75, 8.25, 67)
    mf = mido.MidiFile(file=BytesIO(export_midi(p)))
    assert mf.length == pytest.approx(4)
    ticks = 0
    attacks = []
    for msg in mf.tracks[1]:
        ticks += msg.time
        if msg.type == "note_on":
            attacks.append((ticks, msg.note))
    assert attacks == [(round(t * 120), pitch) for _, t, _, pitch in fast]
    with pytest.raises(ValidationError):
        phrase([Note(p="A4", d=16, shift=0.1)])


def test_ornament_signs_and_appoggiatura_pitch():
    p = phrase(
        [
            Note(p="E4", d=4, ornament="turn"),
            Note(p="E4", d=4, ornament="mordent"),
            Note(p="E4", d=4, ornament="trill"),
            Note(p="E4", d=4, ornament="appoggiatura", grace="D#4"),
        ]
    )
    assert [pitch for _, _, _, pitch in performance(p, 0)[:7]] == [66, 64, 62, 64, 64, 62, 64]
    assert [pitch for _, _, _, pitch in performance(p, 0)[-2:]] == [63, 64]
    notes = fromstring(musicxml(p)).findall("part")[0].findall("measure/note")
    assert len(notes) == 5 and sum(int(n.findtext("duration", "0")) for n in notes) == 16
    for n, mark in zip(notes, ["turn", "mordent", "trill-mark"]):
        assert n.find("notations/ornaments/" + mark) is not None
    assert notes[-2].find("grace").attrib["slash"] == "no"
    assert notes[-2].findtext("pitch/alter") == "1"
    text = lilypond(p).decode()
    assert all("\\" + symbol in text for symbol in ("turn", "mordent", "trill", "appoggiatura"))
    assert "dis'8" in text


def test_custom_realization_and_preserving_multiple_syllables():
    p = phrase([Note(p="D4", d=8, ornament="trill"), Note(p="A4", d=8, ornament="appoggiatura")])
    p.ornament_style = "custom"
    p.ornament_rate = 5
    p.ornament_lean = 35
    slow = performance(p, 0)
    p.ornament_rate = 16
    fast = performance(p, 0)
    assert len(fast) > len(slow)
    assert fast[-2][2] == pytest.approx(0.35 * 8)
    p = phrase([Note(p="D4", d=2, lyric="a"), Note(p="C4", d=6, lyric="b"), Note(p="R", d=8)])
    assert not detect(p.bars[0])
