from io import BytesIO
from zipfile import ZIP_DEFLATED, ZipFile

import pytest

from server.accuracy import compare
from server.exports import musicxml
from server.music import Note
from server.reference import inspect_musicxml, read_musicxml
from server.study import study


def synthetic():
    return b"""<?xml version="1.0" encoding="UTF-8"?>
    <!DOCTYPE score-partwise PUBLIC "-//Recordare//DTD MusicXML 4.0 Partwise//EN"
       "http://www.musicxml.org/dtds/partwise.dtd">
    <score-partwise xmlns="http://www.musicxml.org/ns/musicxml">
    <part-list><score-part id="v"><part-name>Violino II</part-name></score-part></part-list>
    <part id="v"><measure number="0" implicit="yes">
    <attributes><divisions>8</divisions><key><fifths>0</fifths><mode>major</mode></key>
    <time><beats>2</beats><beat-type>4</beat-type></time></attributes>
    <sound tempo="100"/>
    <note><pitch><step>A</step><octave>4</octave></pitch><duration>4</duration></note>
    </measure><measure number="1">
    <barline location="left"><repeat direction="forward"/></barline>
    <note><pitch><step>C</step><octave>5</octave></pitch><duration>16</duration>
    <notations><ornaments><turn/></ornaments></notations></note>
    <barline location="right"><repeat direction="backward"/></barline>
    </measure></part></score-partwise>"""


def test_full_study_roundtrip_figure_slur_lyric_grace_ornament_and_optional_keyboard():
    p = study()
    p.print_keyboard = True
    p.bars[0].parts[0][0].lyric = "È"
    p.bars[0].parts[0][0].ornament = "appoggiatura"
    p.bars[0].parts[0][0].grace = "Bb4"
    p.bars[1].parts[1][0].ornament = "trill"
    p.bars[0].figures = {3: "6", 5: "7/#3"}
    data = musicxml(p)
    info = inspect_musicxml(data)
    assert len(info["parts"]) == 5 and info["mapping"] == ["P1", "P2", "P3", "P4"]
    q = read_musicxml(data, tuning=415)
    assert q.title == p.title and q.key == p.key and q.tuning == 415
    result = compare(q, p)
    assert result["exact"]["matched"] == 384
    assert result["figures"]["literal"]["f1"] == 1
    assert q.bars[0].slurs == p.bars[0].slurs and q.bars[0].figures_edited
    assert q.bars[0].parts[0][0] == p.bars[0].parts[0][0]
    assert q.bars[1].parts[1][0].ornament == "trill"


def test_repeat_pickup_transpose_and_mapping():
    assert inspect_musicxml(synthetic()) == dict(
        parts=[dict(id="v", name="Violino II")], measures=2, mapping=["", "", "v", ""]
    )
    p = read_musicxml(synthetic(), transpose=2)
    assert p.key == "D major" and p.bpm == 100
    assert [b.source_measure for b in p.bars] == [1, 2, 2]
    assert p.bars[0].pickup == 6
    assert p.bars[0].parts[2] == [Note(p="R", d=6), Note(p="B4", d=2)]
    assert p.bars[1].parts[2][0].p == "D5"
    p.bars[1].parts[2][0].p = "A4"
    assert p.bars[2].parts[2][0].p == "D5"
    q = read_musicxml(synthetic(), mapping=["v", "", "", ""], order=[2, 1], bpm=120)
    assert [b.source_measure for b in q.bars] == [2, 1] and q.starts == [0, 1, 2]
    assert q.bars[0].parts[0][0].ornament == "turn"
    assert q.bars[0].parts[2][0].p == "R"


def test_mxl_uses_internal_container_entry_and_rejects_entities():
    def pack(content):
        data = BytesIO()
        with ZipFile(data, "w", ZIP_DEFLATED) as z:
            z.writestr(
                "META-INF/container.xml",
                '<container xmlns="urn:oasis"><rootfiles><rootfile full-path="scores/data.xml"/></rootfiles></container>',
            )
            z.writestr("scores/data.xml", content)
        return data.getvalue()

    assert read_musicxml(pack(synthetic())).meter == "2/4"
    with pytest.raises(ValueError, match="entity declarations"):
        read_musicxml(pack(b'<!DOCTYPE test [<!ENTITY x "abc">]><test/>'))
    with pytest.raises(ValueError, match="MXL"):
        read_musicxml(b"PK invalid")


@pytest.mark.parametrize(
    ("data", "options", "err"),
    [
        (synthetic(), dict(mapping=["v", "v", "", ""]), "only once"),
        (synthetic(), dict(mapping=["x", "", "", ""]), "part IDs"),
        (synthetic(), dict(order=[0]), "one-based"),
        (synthetic(), dict(order=[3]), "one-based"),
        (synthetic(), dict(order=[2] * 4001), "one-based"),
        (synthetic(), dict(transpose=80), "Transpose"),
        (synthetic().replace(b"<duration>4", b"<duration>3"), {}, "sixteenth"),
        (synthetic().replace(b"<pitch>", b"<chord/><pitch>"), {}, "monophonic"),
        (synthetic().replace(b"<beats>2", b"<beats>5"), {}, "meter"),
        (synthetic().replace(b'<repeat direction="forward"/>', b"<ending/>"), {}, "performance order"),
        (b"<x/>", {}, "partwise"),
        (b"broken", {}, "MusicXML"),
    ],
)
def test_invalid_score_and_mapping(data, options, err):
    with pytest.raises(ValueError, match=err):
        read_musicxml(data, **options)


def test_ties_link_segments_but_not_reattacks():
    xml = synthetic().replace(
        b"<duration>16</duration>",
        b'<duration>10</duration><tie type="start"/></note><note><pitch><step>C</step><octave>5</octave></pitch><duration>6</duration><tie type="stop"/>',
    )
    p = read_musicxml(xml)
    assert [n.tie for n in p.bars[1].parts[2]] == [True, True, False]
    assert compare(p, read_musicxml(synthetic()))["exact"]["f1"] == 1


def test_pickup_roundtrip_omits_only_the_initial_rest_padding():
    from xml.etree import ElementTree as ET

    from server.exports import lilypond

    p = read_musicxml(synthetic())
    p.print_keyboard = True
    xml = musicxml(p)
    for part in ET.fromstring(xml).findall("part"):
        first = part.find("measure")
        assert first.get("implicit") == "yes" and first.get("number") == "0"
        assert sum(int(n.findtext("duration")) for n in first.findall("note")) == 2
    assert read_musicxml(xml).bars[0].pickup == 6
    assert lilypond(p).count(rb"\partial 16*2") == 5
    p.bars[0].parts[0][0].p = "A4"
    assert b"implicit" not in musicxml(p)
    assert rb"\partial" not in lilypond(p)
