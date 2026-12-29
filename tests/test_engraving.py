"""The two print formats preserve independent layout, written detail and text."""

from xml.etree.ElementTree import fromstring

import pytest
from pydantic import ValidationError

from server.exports import lilypond, musicxml
from server.music import Bar, Layout, Note, Project
from server.study import study


def one_bar(notes, meter="4/4"):
    d = int(meter[0]) * 16 // int(meter[2])
    bar = Bar(
        parts=[notes, [Note(p="R", d=d)], [Note(p="R", d=d)], [Note(p="D3", d=d)]],
        figures={0: "7/#3", 8: "6"},
    )
    return Project(
        id="study",
        title="Test",
        bpm=72,
        key="G major",
        tuning=415,
        meter=meter,
        bars=[bar],
        starts=[0, 3],
        duration=3,
    )


@pytest.mark.parametrize(
    ("paper", "width", "height"), [("letter", 215.9, 279.4), ("a4", 210, 297), ("a3", 297, 420)]
)
def test_paper_scaling_and_breaks(paper, width, height):
    p = study()
    p.layout = Layout(paper=paper, staff_size=18, system_bars=6, breaks=[3, 12, 23])
    p.print_keyboard = True
    root = fromstring(musicxml(p))
    scaling = root.find("defaults/scaling")
    unit = float(scaling.findtext("millimeters")) / float(scaling.findtext("tenths"))
    assert unit * 40 == pytest.approx(18 * 25.4 / 72.27, abs=0.00001)
    page = root.find("defaults/page-layout")
    assert float(page.findtext("page-width")) * unit == pytest.approx(width, abs=0.01)
    assert float(page.findtext("page-height")) * unit == pytest.approx(height, abs=0.01)
    for part in root.findall("part"):
        starts = [
            int(m.get("number"))
            for m in part.findall("measure")
            if m.find("print[@new-system='yes']") is not None
        ]
        assert starts == [4, 7, 13, 19, 24]
    programs = root.findall("part-list/score-part/midi-instrument/midi-program")
    assert [int(n.text) for n in programs] == [54, 41, 41, 43, 7]
    ly = lilypond(p).decode()
    assert '#(set-paper-size "' + paper + '")' in ly
    assert "#(set-global-staff-size 18)" in ly
    assert ly.count(r"\break") == 5 and ly.count(r"\noBreak") == 18
    assert r"\new Lyrics" not in ly


def test_auto_spacing_honors_individual_breaks_and_validates_layout():
    p = study()
    p.layout.breaks = [2, 7]
    ly = lilypond(p).decode()
    assert ly.count(r"\break") == 2 and r"\noBreak" not in ly
    for entry in ({"paper": "other"}, {"staff_size": 25}, {"system_bars": 13}, {"breaks": [24]}):
        with pytest.raises(ValidationError):
            Project.model_validate(p.model_dump() | {"layout": entry})


def test_accidentals_lyrics_and_figures():
    p = one_bar(
        [
            Note(p="F#4", d=2, lyric="Ü"),
            Note(p="F4", d=2, lyric="À"),
            Note(p="F4", d=2),
            Note(p="F#4", d=2),
            Note(p="F5", d=4),
            Note(p="R", d=4),
        ]
    )
    root = fromstring(musicxml(p))
    notes = root.findall("part[@id='P1']/measure/note")
    assert [n.findtext("accidental") for n in notes] == [
        None,
        "natural",
        None,
        "sharp",
        "natural",
        None,
    ]
    assert [n.findtext("lyric/text") for n in notes] == ["Ü", "À", None, None, None, None]
    assert [n.findtext("beam") for n in notes] == [None, None, "begin", "end", None, None]
    stack = root.find("part[@id='P4']/measure/figured-bass")
    assert stack.get("placement") == "below"
    assert [n.text for n in stack.findall("figure/figure-number")] == ["7", "3"]
    ly = lilypond(p).decode()
    assert r'"Ü"8 "À"8 \skip 8 \skip 8 \skip 4 \skip 4' in ly
    assert "<7 3+>16*8" in ly


def test_compound_beaming_and_hooks():
    p = one_bar([Note(p="C4", d=d) for d in [2, 2, 2, 3, 1, 2]], "6/8")
    notes = fromstring(musicxml(p)).findall("part[@id='P1']/measure/note")
    assert [n.findtext("beam") for n in notes] == ["begin", "continue", "end"] * 2
    assert notes[4].findtext("beam[@number='2']") == "backward hook"
    assert "c'8[ c'8 c'8] c'8.[ c'16 c'8]" in lilypond(p).decode()


def test_titles_and_syllables_stay_literal():
    text = 'À & < > " \\ #() %{}'
    p = one_bar([Note(p="A4", d=16, lyric=text)])
    p.title = text + "\n"
    xml = fromstring(musicxml(p))
    assert xml.findtext("work/work-title") == text + " "
    assert xml.findtext("part/measure/note/lyric/text") == text
    ly = lilypond(p).decode()
    assert r'title = "À & < > \" \\ #() %{} "' in ly
    assert r'"À & < > \" \\ #() %{}"1' in ly
