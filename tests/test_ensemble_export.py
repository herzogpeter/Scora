"""Coverage of ties, independent lines, pitch bend and written/concert pitch."""

import subprocess
from io import BytesIO
from xml.etree.ElementTree import fromstring

import mido
import pytest

from server.ensemble import EnsembleNote, EnsembleScore, Measure, Symbol, Track
from server.ensemble_export import PPQ, lily_bytes, midi_bytes, xml_bytes
from server.preview import binary


def sample():
    def n(track, pitch, start=0, duration=1, **fields):
        return EnsembleNote(track=track, pitch=pitch, start=start, duration=duration, **fields)

    return EnsembleScore(
        title='Test "A" & B',
        tracks=[
            Track(id="a", name="Keys", family="piano"),
            Track(id="b", name="Clarinet", family="woodwind", transpose=-2, program=71),
            Track(id="d", name="Kit", family="drums", clef="percussion"),
            Track(id="g", name="Guitar", family="guitar", clef="tab", strings=[64, 59, 55, 50, 45, 40]),
            Track(id="s", name="Singer", family="voice"),
        ],
        bars=[
            Measure(
                notes=[
                    n("a", 60, duration=4, tie=True),
                    n("a", 64, duration=4, cents=50),
                    n("a", 67, duration=1),
                    n("a", 69, start=0.5, duration=0.5, voice=2),
                    n("b", 58),
                    n("d", 36),
                    n("d", 42),
                    n("g", 65, string=1, fret=1),
                    *[
                        n("s", 60 + i, i / 3, 1 / 3, tuplet=3, lyric="la" if i == 0 else "")
                        for i in range(3)
                    ],
                ],
                section="Test",
                chords=[Symbol(start=0, symbol="C")],
            ),
            Measure(start=2, end=4.5, meter="5/8", bpm=60, key="G minor", notes=[n("a", 60)]),
        ],
    )


def test_xml():
    root = fromstring(xml_bytes(sample()))
    assert root.findtext("work/work-title") == 'Test "A" & B'
    parts = root.findall("part")
    assert len(parts) == 5
    bar = parts[0].find("measure")
    assert len(bar.findall("backup")) == 2 and bar.find("note/chord") is not None
    assert bar.findtext("note/chord/../pitch/alter") == "0.5"
    assert [n.get("type") for n in parts[0].findall("measure/note/tie")] == ["start", "stop"]
    assert parts[1].findtext("measure/attributes/transpose/chromatic") == "-2"
    assert parts[1].findtext("measure/note/pitch/step") == "C"
    assert parts[2].find("measure/note/unpitched") is not None
    assert parts[3].findtext("measure/note/notations/technical/fret") == "1"
    assert parts[4].findtext("measure/note/lyric/text") == "la"
    assert parts[4].findtext("measure/note/time-modification/actual-notes") == "3"
    for part in parts:
        for i, measure in enumerate(part.findall("measure")):
            total = sum(
                int(n.findtext("duration")) for n in measure.findall("note") if n.find("chord") is None
            )
            total -= sum(int(d.text) for d in measure.findall("backup/duration"))
            assert total == PPQ * (4, 2.5)[i]


def test_concert_midi():
    stream = mido.MidiFile(file=BytesIO(midi_bytes(sample())))
    events = list(stream)
    attacks = [e for e in events if e.type == "note_on"]
    assert len(attacks) == 11 and any(e.note == 58 for e in attacks)
    assert [e.note for e in attacks if e.channel == 9] == [36, 42]
    assert any(e.type == "pitchwheel" and e.pitch != 0 for e in events)
    assert [e.text for e in events if e.type == "lyrics"] == ["la"]
    assert stream.length == pytest.approx(4.5)


def test_large_ensemble():
    p = EnsembleScore(
        tracks=[Track(id=f"s{i}", name=f"Staff {i}") for i in range(32)], bars=[Measure()]
    )
    stream = mido.MidiFile(file=BytesIO(midi_bytes(p)))
    assert len(stream.tracks) == 33
    assert max(e.port for e in stream if e.type == "midi_port") == 2


def test_lily(tmp_path):
    text = lily_bytes(sample()).decode()
    assert (
        r"\time 5/8" in text and r"\tuplet 3/2" in text and "TabStaff" in text and "DrumStaff" in text
    )
    assert r"\"A\"" in text
    if not binary():
        pytest.skip("LilyPond not installed")
    (tmp_path / "score.ly").write_text(text)
    result = subprocess.run(
        [binary(), "-dno-point-and-click", "score.ly"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0 and "barcheck failed" not in result.stderr, result.stderr
    assert (tmp_path / "score.pdf").is_file()


def test_xml_keeps_sparse_voice_numbers_across_barline_and_allocates_extra_lanes():
    def tone(pitch, voice, duration=1, tie=False):
        return EnsembleNote(track="v", pitch=pitch, voice=voice, start=0, duration=duration, tie=tie)

    p = EnsembleScore(
        tracks=[Track(id="v", name="Piano")],
        bars=[
            Measure(notes=[tone(60, 2, 4, True)]),
            Measure(start=2, end=4, notes=[tone(60, 2), tone(72, 1), tone(76, 1, 2)]),
        ],
    )
    first, second = fromstring(xml_bytes(p)).findall("part/measure")
    assert first.find("backup") is None
    assert first.findtext("note/voice") == "2"
    assert second.findtext("note/tie[@type='stop']/../voice") == "2"
    assert {
        note.findtext("voice") for note in second.findall("note") if note.find("pitch") is not None
    } == {"1", "2", "3"}
    assert [int(e.text) for e in second.findall("backup/duration")] == [4 * PPQ] * 2
