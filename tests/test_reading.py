"""Original miniature scores. No models, project library or network required."""

from io import BytesIO
from xml.etree.ElementTree import fromstring

import mido
import pytest

from server.audition import plan
from server.ensemble import EnsembleNote, EnsembleScore, Measure, Symbol, Track
from server.ensemble_export import PPQ, midi_bytes, xml_bytes
from server.reading import Reading, _verify, rewrite


def note(at, length, staff="a", **kw):
    return EnsembleNote(track=staff, pitch=61, start=at, duration=length, **kw)


def score(*bars):
    return EnsembleScore(
        tracks=[Track(id="a", name="Piano", family="piano"), Track(id="b", name="Horn")],
        bars=list(bars),
        accepted=["finding"],
        revision=7,
    )


def read(p, rate="same", meter="4/4", pickup=0):
    return rewrite(Reading(score=p, rate=rate, meter=meter, pickup=pickup))


def times(p):
    return sorted(
        (e["track"], e["pitch"], e["velocity"], e["cents"], e["start"], e["end"])
        for e in plan(p)["events"]
    )


def test_double_preserves_duplicate_ties_repeats_and_transfers():
    p = score(
        Measure(
            start=0.25,
            end=2.25,
            notes=[
                note(1, 3, lyric="da", locked=True, velocity=51, tie=True),
                note(1, 2, velocity=39),
                note(1, 2, "b", cents=-8, voice=2),
                note(2, 1),
                note(3, 1),
            ],
        ),
        Measure(start=2.25, end=4.25, notes=[note(0, 1), note(1, 1)]),
    )
    before = p.model_dump_json()
    result = read(p, "double")
    q = result["score"]
    assert q.revision == 7 and q.accepted == p.accepted
    assert p.model_dump_json() == before
    assert times(q) == times(p) and len(times(q)) == result["attacks"] == 6
    assert times(q) == sorted(
        [
            ("a", 61, 51, 0, 0.75, 2.75),
            ("a", 61, 39, 0, 0.75, 1.75),
            ("b", 61, 80, -8, 0.75, 1.75),
            ("a", 61, 80, 0, 1.25, 1.75),
            ("a", 61, 80, 0, 1.75, 2.25),
            ("a", 61, 80, 0, 2.75, 3.25),
        ]
    )
    assert result["splits"] == 3 and len(q.bars) == 4
    assert [(b.bpm, b.start) for b in q.bars] == [(240, i + 0.25) for i in range(4)]
    assert q.bars[0].notes[0].id == p.bars[0].notes[0].id
    assert q.bars[0].notes[0].tie and q.bars[1].notes[0].tie and q.bars[1].notes[0].locked
    assert [n.lyric for b in q.bars for n in b.notes if n.lyric] == ["da"]
    xml = fromstring(xml_bytes(q))
    assert len(xml.findall(".//tie[@type='start']")) == len(xml.findall(".//tie[@type='stop']")) == 4
    midi = mido.MidiFile(file=BytesIO(midi_bytes(q)))
    assert sum(e.type == "note_on" for e in midi) == 6
    assert sum(e.type == "note_off" for e in midi) == 6
    assert midi.length == pytest.approx(4)
    assert times(read(q, "half")["score"]) == times(p)


@pytest.mark.parametrize("rate", ["half", "same", "double"])
@pytest.mark.parametrize("meter", ["3/4", "4/4", "6/8", "7/8"])
def test_edges_and_pickup(rate, meter):
    p = score(
        *[
            Measure(
                start=2 * j, end=2 * j + 2, notes=[note(i / 4, 0.25, velocity=i + 1) for i in range(16)]
            )
            for j in range(3)
        ]
    )
    result = read(p, rate, meter, pickup=0.5)
    q = result["score"]
    assert result["downbeat"] == {"half": 0.5, "same": 0.25, "double": 0.125}[rate]
    assert times(p) == times(q)
    assert all(n.duration > 0 and n.start < b.quarters for b in q.bars for n in b.notes)
    assert q.bars[-1].end == 6


def test_offsets_chord_pedal_and_partial_close():
    p = score(
        Measure(
            notes=[note(0, 3, technique="pedal"), note(1, 0.5, offset=-0.25)],
            chords=[Symbol(start=2, symbol="Db")],
            section="Intro",
        )
    )
    q = read(p, "half", pickup=1)["score"]
    assert q.bars[0].section == "Intro"
    assert [b.meter for b in q.bars] == ["1/4", "1/4"]
    assert q.bars[1].chords[0].start == 0
    assert q.bars[0].notes[1].offset == -0.125
    assert times(q) == times(p)
    assert [e["end"] for e in plan(q, sustain=False)["events"]] == [1.5, 0.75]


def test_wrong_clock_or_lost_duplicate_is_not_equivalent():
    p = score(Measure(notes=[note(0, 1), note(0, 1), note(1, 1)]))
    for change in ("end", "pitch", "lane", "remove", "offset", "voice", "release"):
        q = p.model_copy(deep=True)
        b = q.bars[0]
        n = b.notes[0]
        if change == "end":
            b.end = 3
        elif change == "pitch":
            n.pitch += 1
        elif change == "lane":
            n.track = "b"
        elif change == "remove":
            b.notes.pop(0)
        elif change == "offset":
            n.offset = 0.125
        elif change == "voice":
            n.voice = 2
        else:
            n.duration -= 1 / PPQ
        with pytest.raises(ValueError):
            _verify(p, q)


def test_abstain_without_mutating_when_unrepresentable():
    for p, rate, reason in [
        (score(Measure(swing=0.65)), "same", "swing"),
        (score(Measure(bpm=251)), "double", "tempo"),
        (score(Measure(notes=[note(0, 1, tie=True)])), "same", "unmatched"),
        (score(Measure(notes=[note(1.75, 1, offset=0.3)])), "double", "offset"),
        (score(Measure(notes=[note(0, 1 / PPQ)])), "half", "short"),
        (score(Measure(pulses=[0.13, 0.48, 0.75], notes=[note(1, 1)])), "half", "timing"),
        (score(Measure(), Measure(start=2, end=4, section="B")), "half", "section"),
    ]:
        original = p.model_dump_json()
        with pytest.raises(ValueError, match=reason):
            read(p, rate)
        assert p.model_dump_json() == original


def test_expressive_map_when_exactly_representable():
    p = score(Measure(pulses=[0.25, 0.5, 0.875], notes=[note(1, 2)]))
    q = read(p, "double")["score"]
    assert q.bars[1].pulses == [0.375, 0.75, 0.875]
    assert times(p) == times(q)


def test_three_bar_tie_chain_triplets_and_repeated_boundaries():
    p = score(
        Measure(
            notes=[note(i / 3, 1 / 3, tuplet=3) for i in range(9)] + [note(3, 1, tie=True, velocity=23)]
        ),
        Measure(start=2, end=4, notes=[note(0, 4, tie=True)]),
        Measure(start=4, end=6, notes=[note(0, 1), note(1, 1), note(2, 1), note(3, 1)]),
    )
    for rate in ("half", "double"):
        result = read(p, rate, "3/4", 0.5)
        for actual, original in zip(times(result["score"]), times(p), strict=True):
            assert actual[:4] == original[:4]
            assert actual[4:] == pytest.approx(original[4:], abs=1e-12)
        assert result["attacks"] == 13
        events = plan(result["score"])["events"]
        assert [(n["start"], n["end"]) for n in events if n["velocity"] == 23] == [(1.5, 4.5)]


def test_bound_limits_deny_lossy_pulse_changes():
    p = score(Measure(meter="32/1"), Measure(meter="32/1", start=2, end=4))
    with pytest.raises(ValueError, match="4,000"):
        read(p, "double", "1/32")
    with pytest.raises(ValueError, match="partial"):
        read(score(Measure(meter="1/32")), "half")
    with pytest.raises(ValueError, match="meter"):
        read(p, meter="3/5")
    with pytest.raises(ValueError, match="pickup"):
        read(p, pickup=4)


def test_written_tempo_and_performed_clock_are_independent():
    # The page says 90 but this bar of four quarters actually lasts two seconds.
    p = score(Measure(start=1, end=3, bpm=90, notes=[note(1, 2)]))
    q = read(p, "double")["score"]
    assert [(b.start, b.end, b.bpm) for b in q.bars] == [(1, 2, 180), (2, 3, 180)]
    assert times(q) == [("a", 61, 80, 0, 1.5, 2.5)]
    # Flattening the tempo label cannot repair a displaced interior bar line.
    wrong = q.model_copy(deep=True)
    wrong.bars[0].end = wrong.bars[1].start = 2.1
    with pytest.raises(ValueError, match="timing"):
        _verify(p, wrong)


def test_pedal_must_not_hide_an_early_key_release():
    p = score(Measure(notes=[note(0, 4, technique="pedal"), note(1, 1, voice=2)]))
    wrong = p.model_copy(deep=True)
    wrong.bars[0].notes[1].duration = 0.5
    assert times(p) == times(wrong)
    with pytest.raises(ValueError, match="timing"):
        _verify(p, wrong)


def midi_notes(p):
    """Read actual key-down pairs. A second live key of the same number is ambiguous."""
    midi = mido.MidiFile(file=BytesIO(midi_bytes(p)))
    spans = []
    for track in midi.tracks:
        down = {}
        at = 0
        port = 0
        for e in track:
            at += e.time
            if e.type == "midi_port":
                port = e.port
            if e.type not in ("note_on", "note_off"):
                continue
            key = (port, e.channel, e.note)
            if e.type == "note_on":
                assert key not in down, f"Unison already playing on {key}"
                down[key] = (at, e.velocity)
            else:
                start, velocity = down.pop(key)
                spans.append((start / PPQ, at / PPQ, velocity, key))
        assert not down
    return sorted(spans)


def test_duplicate_midi_releases_remain_independent_through_rebarring():
    original = score(
        Measure(
            notes=[
                note(0, 4, tie=True, velocity=90),
                note(0, 4, tie=True, velocity=70),
                note(2, 1, velocity=50, offset=-0.25),
            ]
        ),
        Measure(
            start=2,
            end=4,
            notes=[note(0, 2), note(0, 1), note(1, 1, velocity=40), note(2, 1, velocity=60)],
        ),
    )
    for p, factor in [(original, 1), (read(original, "double", pickup=0.5)["score"], 2)]:
        spans = midi_notes(p)
        assert [(a / factor, z / factor, v) for a, z, v, _ in spans] == [
            (0, 5, 70),
            (0, 6, 90),
            (1.75, 3, 50),
            (5, 6, 40),
            (6, 7, 60),
        ]
        assert len({key for *_, key in spans}) == 3


def test_midi_channel_reuse_respects_offsets_bends_and_distinct_pitches():
    p = score(
        Measure(
            notes=[
                note(0, 1, velocity=40),
                note(1, 1, velocity=50, offset=-0.125),
                note(1, 1, velocity=60, cents=25),
                note(2, 1, velocity=70),
                EnsembleNote(track="a", pitch=64, start=0, duration=2, velocity=80),
            ]
        )
    )
    heard = {v: key for _, _, v, key in midi_notes(p)}
    assert len({heard[v][:2] for v in (40, 50, 60)}) == 3
    assert heard[70] in (heard[40], heard[50])
    assert heard[80][:2] == heard[40][:2]
    midi = mido.MidiFile(file=BytesIO(midi_bytes(p)))
    assert [e.channel for e in midi if e.type == "pitchwheel"] == [heard[60][1]]
