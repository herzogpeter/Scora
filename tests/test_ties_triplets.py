from io import BytesIO
from xml.etree import ElementTree as ET

import pytest
from mido import MidiFile

from server.exports import export_midi, lilypond, musicxml
from server.music import Bar, Note, Project
from server.reference import read_musicxml


def _score(*parts):
    return Project(
        id="study",
        title="Links",
        key="C major",
        tuning=440,
        bpm=60,
        meter="2/4",
        bars=[
            Bar(parts=[part, [Note(p="R", d=8)], [Note(p="R", d=8)], [Note(p="C3", d=8)]])
            for part in parts
        ],
        starts=[2 * i for i in range(len(parts) + 1)],
        duration=2 * len(parts),
    )


def _events(p):
    track = MidiFile(file=BytesIO(export_midi(p))).tracks[1]
    t = 0
    events = []
    for m in track:
        t += m.time
        if m.type in ("note_on", "note_off"):
            events.append((m.type, t))
    return events


def test_crossbar_ties_and_repeated_pitch_reattack():
    p = _score(
        [Note(p="D4", d=8, tie=True)],
        [Note(p="D4", d=8, tie=True)],
        [Note(p="D4", d=4), Note(p="D4", d=4)],
    )
    xml = musicxml(p)
    notes = ET.fromstring(xml).findall("part[@id='P1']/measure/note")
    for tag in ("tie", "notations/tied"):
        assert [[t.get("type") for t in n.findall(tag)] for n in notes] == [
            ["start"],
            ["stop", "start"],
            ["stop"],
            [],
        ]
    assert lilypond(p).count(b"~") == 2
    assert _events(p) == [("note_on", 0), ("note_off", 2400), ("note_on", 2400), ("note_off", 2880)]
    assert _events(read_musicxml(xml)) == _events(p)
    # Cutting the middle bar must not tie two separate attacks of D4.
    assert len(_events(read_musicxml(xml, order=[1, 3]))) == 6


def test_invalid_links_ignored_after_pitch_correction():
    p = _score([Note(p="D4", d=4, tie=True), Note(p="C4", d=4, tie=True)])
    assert len(_events(p)) == 4
    assert ET.fromstring(musicxml(p)).find(".//tie") is None
    assert b"~" not in lilypond(p)


def test_triplets_all_formats_preserve_notation_and_timing():
    p = _score(
        [Note(p=x, d=d, triplet=i) for i, (x, d) in enumerate(zip(["C4", "D4", "E4"], [1, 2, 1]), 1)]
        + [Note(p="R", d=4)]
    )
    p.bars[0].parts[3] = [n.model_copy() for n in p.bars[0].parts[0]]
    p.bars[0].figures = {0: "6", 1: "4", 2: "3", 3: "5"}
    p.print_keyboard = True
    xml = musicxml(p)
    root = ET.fromstring(xml)
    for part in root.findall("part"):
        assert int(part.findtext("measure/attributes/divisions")) == 12
        assert (
            sum(
                int(n.findtext("duration"))
                for n in part.findall("measure/note")
                if n.find("chord") is None
            )
            == 24
        )
    notes = root.findall("part[@id='P1']/measure/note")
    for n in notes[:3]:
        assert n.findtext("duration") == "4"
        assert n.findtext("type") == "eighth"
        assert n.findtext("time-modification/actual-notes") == "3"
        assert n.findtext("time-modification/normal-notes") == "2"
        assert len(n.findall("beam")) == 1
    assert [x.get("type") for x in root.findall("part[@id='P1']/measure/note/notations/tuplet")] == [
        "start",
        "stop",
    ]
    assert r"\tuplet 3/2 { c'8[ d'8 e'8] }" in lilypond(p).decode()
    assert _events(p) == [
        ("note_on", 0),
        ("note_off", 160),
        ("note_on", 160),
        ("note_off", 320),
        ("note_on", 320),
        ("note_off", 480),
    ]
    q = read_musicxml(xml)
    assert q.bars[0].parts == p.bars[0].parts
    assert q.bars[0].figures == p.bars[0].figures
    assert _events(q) == _events(p)


@pytest.mark.parametrize("ordinal", [1, 2, 3])
def test_reject_incomplete_triplet(ordinal):
    with pytest.raises(ValueError, match="triplet"):
        _score([Note(p="C4", d=1, triplet=ordinal), Note(p="C4", d=1), Note(p="C4", d=6)])


def test_transposition_preserves_altered_thirds_against_the_new_signature():
    p = _score([Note(p="Eb4", d=8)])
    p.bars[0].figures = {0: "b3"}
    q = read_musicxml(musicxml(p), transpose=2)
    assert q.key == "D major"
    assert q.bars[0].parts[0][0].p == "F4"
    assert q.bars[0].figures == {0: "n3"}
