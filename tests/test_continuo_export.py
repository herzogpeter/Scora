"""Keyboard export keeps figures independent of the performed realization."""

from io import BytesIO
from xml.etree.ElementTree import fromstring

import mido
import pytest

from server.continuo import keyboard_events
from server.exports import export_midi, lilypond, musicxml
from server.music import Bar, Note, Project


def fixture():
    bar = Bar(
        parts=[[Note(p="R", d=16)] for _ in range(3)] + [[Note(p="D3", d=16)]],
        figures={0: "5/#3"},
    )
    return Project(
        id="study",
        title="Keyboard exports",
        key="G major",
        bpm=60,
        meter="4/4",
        tuning=415,
        bars=[bar],
        starts=[0, 4],
        duration=4,
    )


@pytest.mark.parametrize("style", ["simple", "full", "sparse", "french", "italian"])
def test_style_in_engraving_and_playback(style):
    p = fixture()
    p.continuo_style = style
    expected = 4 if style == "simple" else 5
    assert len(fromstring(musicxml(p)).findall("part")) == expected
    assert lilypond(p).count(b"\\new Staff ") == expected
    midi = mido.MidiFile(file=BytesIO(export_midi(p)))
    track = midi.tracks[-1]
    assert track.name == "Harpsichord"
    time, attacks, releases = 0, [], []
    for event in track:
        time += event.time
        if event.type == "note_on":
            attacks.append((time, event.note))
        elif event.type == "note_off":
            releases.append((time, event.note))
    events = keyboard_events(p, 0)
    assert attacks and attacks == sorted((round(120 * t), note) for t, _, note in events)
    assert releases == sorted((round(120 * (t + d)), note) for t, d, note in events)
    assert midi.length == pytest.approx(4)


def test_print_simple_keyboard_on_request():
    p = fixture()
    p.print_keyboard = True
    root = fromstring(musicxml(p))
    assert root.findall("part-list/score-part")[-1].findtext("part-name") == "Harpsichord"
    assert root.find("part[@id='P5']/measure/note/pitch") is not None
    assert b' instrumentName = "Harpsichord"' in lilypond(p)


def test_manual_keyboard_ties_and_rest_preserve_bass_figures():
    p = fixture()
    p.bars[0].keyboard = {0: ["F#4", "A4"], 5: [], 10: ["Bb4"]}
    root = fromstring(musicxml(p))
    part = root.find("part[@id='P5']")
    assert root.findtext("part[@id='P4']/measure/figured-bass/duration") == "16"
    notes = part.findall("measure/note")
    assert sum(int(n.findtext("duration")) for n in notes if n.find("chord") is None) == 16
    assert [n.findtext("duration") for n in notes if n.find("rest") is not None] == ["4", "1"]
    assert [n.findtext("pitch/alter") for n in (notes[0], notes[-1])] == ["1", "-1"]
    assert len(part.findall("measure/note/chord")) == 2
    for k, kind in enumerate(("start", "start", "stop", "stop")):
        assert notes[k].find("tie").get("type") == kind
        assert notes[k].find("notations/tied").get("type") == kind
    ly = lilypond(p).decode()
    assert ly.index("FiguredBass") < ly.index("Harpsichord")
    assert "<fis' a'>4~ <fis' a'>16 r4 r16 <bes'>4." in ly
