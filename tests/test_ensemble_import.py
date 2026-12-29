"""Local format fixtures. All notes are diagnostic data."""

from io import BytesIO
from zipfile import ZipFile

import mido
import pytest

from server.ensemble import EnsembleNote, EnsembleScore, Measure, Symbol
from server.ensemble_export import midi_bytes, xml_bytes
from server.ensemble_import import read_score
from server.profiles import INSTRUMENTS, tracks


def _n(pitch, start=0, duration=1, track="cl", **kw):
    return EnsembleNote(track=track, pitch=pitch, start=start, duration=duration, **kw)


def _score():
    return EnsembleScore(
        title="Étude",
        tracks=[INSTRUMENTS["cl"], INSTRUMENTS["kit"]],
        bars=[
            Measure(
                meter="3/4",
                key="G minor",
                bpm=90,
                notes=[
                    _n(60, duration=3, tie=True, lyric="ah"),
                    _n(64, duration=3),
                    _n(58, 0.5, voice=2),
                    _n(38, track="kit"),
                ],
                chords=[Symbol(start=1.25, symbol="Cm7/G")],
                section="A",
            ),
            Measure(start=2, end=4, meter="4/4", bpm=120, notes=[_n(60), _n(67, 1.5, 1.5)]),
        ],
    )


@pytest.mark.parametrize("writer", [xml_bytes, midi_bytes])
def test_roundtrip(writer):
    s = read_score(writer(_score()))
    assert s.title == "Étude"
    assert len(s.tracks) == 2
    assert s.tracks[0].program == 71 and s.tracks[1].family == "drums"
    a, b = s.bars
    assert a.meter == "3/4" and b.meter == "4/4" and a.key == "G minor"
    assert a.bpm == pytest.approx(90, abs=0.001)
    assert a.end == pytest.approx(2, abs=0.001) and b.end == pytest.approx(4, abs=0.001)
    assert a.chords == [Symbol(start=1.25, symbol="Cm7/G")]
    assert a.section == "A"
    notes = {n.pitch: n for n in a.notes}
    assert set(notes) == {60, 64, 58, 38}
    assert notes[60].tie and notes[60].lyric == "ah"
    # MIDI combines the tied note into a longer sounding event. It cannot
    # express the written chord's shared voice on that first measure.
    if writer is xml_bytes:
        assert notes[60].voice == notes[64].voice
    assert notes[58].voice not in {notes[60].voice, notes[64].voice}
    assert notes[58].start == 0.5 and notes[38].track == s.tracks[1].id
    assert sorted((n.start, n.pitch, n.duration) for n in b.notes) == [(0, 60, 1), (1.5, 67, 1.5)]


@pytest.mark.parametrize("writer", [xml_bytes, midi_bytes])
def test_orchestral_programs_and_concert_pitches(writer):
    roster = tracks("orchestra")
    original = [_n((t.low + t.high) // 2, track=t.id) for t in roster]
    score = EnsembleScore(tracks=roster, bars=[Measure(notes=original)])
    imported = read_score(writer(score))
    pitches = {n.track: n.pitch for n in imported.bars[0].notes}
    assert [(t.name, t.program, pitches[t.id]) for t in imported.tracks] == [
        (t.name, t.program, n.pitch) for t, n in zip(roster, original, strict=True)
    ]


def test_mxl_staves_backup_repeat():
    xml = b"""<score-partwise><part id="K"><measure>
    <attributes><divisions>6</divisions><staves>2</staves>
    <clef number="2"><sign>F</sign></clef></attributes>
    <note><pitch><step>A</step><octave>4</octave></pitch><duration>2</duration><staff>1</staff></note>
    <backup><duration>2</duration></backup>
    <forward><duration>6</duration></forward>
    <note><pitch><step>A</step><octave>2</octave></pitch><duration>6</duration><staff>2</staff></note>
    <barline><repeat direction="backward"/></barline>
    </measure></part></score-partwise>"""
    data = BytesIO()
    with ZipFile(data, "w") as z:
        z.writestr(
            "META-INF/container.xml",
            '<container><rootfiles><rootfile full-path="x.xml"/></rootfiles></container>',
        )
        z.writestr("x.xml", xml)
    s = read_score(data.getvalue())
    assert len(s.bars) == 2 and len(s.tracks) == 2
    assert s.tracks[1].clef == "bass"
    assert s.bars[0].notes[1].start == 1 and s.bars[0].notes[0].duration == pytest.approx(1 / 3)
    assert s.bars[0].notes[0].id != s.bars[1].notes[0].id
    assert len(read_score(xml, [1]).bars) == 1


def _midi(*messages):
    f = mido.MidiFile(type=0, ticks_per_beat=480)
    f.add_track().extend(messages)
    data = BytesIO()
    f.save(file=data)
    return data.getvalue()


def test_tempo_inside_measure_and_channel_split():
    data = _midi(
        mido.Message("note_on", note=60),
        mido.Message("note_on", note=50, channel=1),
        mido.MetaMessage("set_tempo", tempo=1000000, time=960),
        mido.Message("note_on", note=60, velocity=0, time=960),
        mido.Message("note_off", note=50, channel=1),
    )
    s = read_score(data)
    assert len(s.tracks) == 2 and len(s.bars) == 1
    assert s.bars[0].end == 3 and s.bars[0].pulses == pytest.approx([1 / 6, 1 / 3, 2 / 3])


@pytest.mark.parametrize(
    "data",
    [
        b"",
        b"MThd",
        b"<score-timewise/>",
        b"<!ENTITY a 'x'>",
        midi_bytes(_score())[:-1],
        _midi(mido.Message("note_on")),
    ],
)
def test_bad_input(data):
    with pytest.raises(ValueError):
        read_score(data)


def test_order_rejected_for_midi_and_invalid_xml_positions():
    with pytest.raises(ValueError, match="performance order"):
        read_score(midi_bytes(_score()), [1])
    with pytest.raises(ValueError, match="one-based"):
        read_score(xml_bytes(_score()), [0])


def test_named_transposing_part_pickup_scoped_voice_and_repeated_order():
    source = b"""<score-partwise><part-list><score-part id="X"><part-name>Clarinet</part-name>
    </score-part></part-list><part id="X"><measure implicit="yes">
    <attributes><divisions>2</divisions><key><fifths>2</fifths></key><time>
    <beats>3</beats><beat-type>4</beat-type></time>
    <transpose><chromatic>-2</chromatic></transpose></attributes>
    <direction><direction-type><metronome><beat-unit>half</beat-unit>
    <per-minute>45</per-minute></metronome></direction-type></direction>
    <note><pitch><step>D</step><octave>4</octave></pitch>
    <voice>melody</voice><duration>1</duration></note></measure>
    <measure><note><pitch><step>E</step><octave>4</octave></pitch>
    <voice>melody</voice><duration>6</duration></note></measure></part></score-partwise>"""
    doc = read_score(source, [1, 2, 2])
    assert doc.tracks[0].program == 71
    assert doc.tracks[0].transpose == -2
    assert [m.notes[0].pitch for m in doc.bars] == [60, 62, 62]
    assert all(m.bpm == 90 and m.key == "C major" for m in doc.bars)
    assert doc.bars[0].meter == "1/8" and doc.bars[1].meter == "3/4"
    assert doc.bars[-1].end == pytest.approx(6.5 * 60 / 90)


def test_rejects_excessive_midi_span_and_invalid_time_values():
    data = _midi(mido.Message("note_on"), mido.Message("note_off", time=480 * 4 * 4001))
    with pytest.raises(ValueError, match="4,000"):
        read_score(data)
    with pytest.raises(ValueError, match="variable length"):
        read_score(data[:22] + b"\xff" * 5 + data[27:])
    with pytest.raises(ValueError, match="12 MiB"):
        read_score(b"x" * (12 * 1024**2 + 1))
