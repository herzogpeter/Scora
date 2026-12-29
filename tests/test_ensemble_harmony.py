from xml.etree.ElementTree import fromstring

import pytest

from server.ensemble import EnsembleNote, EnsembleScore, Measure, Symbol, Track
from server.ensemble_export import PPQ, lily_bytes, xml_bytes
from server.ensemble_harmony import infer

TRACKS = [Track(id="p", name="Piano", family="piano"), Track(id="k", name="Kit", family="drums")]


def n(p, start=0, duration=1, track="p", cents=0):
    return EnsembleNote(track=track, pitch=p, start=start, duration=duration, cents=cents)


@pytest.mark.parametrize(
    "notes,label",
    [
        ([60, 64, 67], "C"),
        ([52, 60, 67], "C/E"),
        ([55, 60, 63], "Cm/G"),
        ([60, 64, 67, 70], "C7"),
        ([60, 64, 67, 71], "Cmaj7"),
        ([60, 64, 67, 70, 74], "C9"),
        ([60, 63, 67, 70, 74], "Cm9"),
        ([60, 63, 66, 70], "Cm7b5"),
        ([60, 64, 67, 74], "Cadd9"),
        ([61, 65, 68], "Db"),
        ([60, 64, 67, 69], "C6"),
    ],
)
def test_forms_and_inversions(notes, label):
    score = Measure(key="F major", notes=[n(p) for p in notes])
    assert infer(score, TRACKS) == [Symbol(start=0, symbol=label)]


def test_held_notes_and_repeated_attacks():
    score = Measure(
        notes=[
            n(48, duration=4),
            n(64, 0.5),
            n(67, 0.5),
            n(64, 1.5),
            n(67, 1.5),
            n(63, 2.5),
            n(67, 2.5),
        ]
    )
    assert infer(score, TRACKS) == [Symbol(start=0.5, symbol="C"), Symbol(start=2.5, symbol="Cm")]


def test_no_unsupported_harmony():
    for notes in [
        [],
        [n(60), n(64), n(67, track="k")],
        [n(60), n(64, 1), n(67, 2)],
        [n(60), n(64), n(67, cents=50)],
        [n(60), n(64), n(67), n(61)],
        [n(60), n(72), n(76)],
    ]:
        assert infer(Measure(notes=notes), TRACKS) == []


def test_xml_harmony_and_escaped_text():
    text = 'free "x" <&> #()'
    bar = Measure(chords=[Symbol(start=0.5, symbol="Dbmaj7/Ab"), Symbol(start=2, symbol=text)])
    score = EnsembleScore(tracks=TRACKS, bars=[bar])
    xml = fromstring(xml_bytes(score))
    assert len(xml.findall(".//harmony")) == 1
    chord = xml.find(".//harmony")
    assert chord.findtext("root/root-alter") == "-1"
    assert chord.findtext("kind") == "major-seventh"
    assert chord.findtext("bass/bass-step") == "A"
    assert int(chord.findtext("offset")) == PPQ // 2
    assert xml.findtext(".//words") == text
    ly = lily_bytes(score).decode()
    assert "Dbmaj7/Ab" in ly and r"free \"x\" <&> #()" in ly
