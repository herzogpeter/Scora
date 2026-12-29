from analysis.accuracy.genre_bench import playback
from server.audition import plan
from server.ensemble import EnsembleNote, EnsembleScore, Measure, Track


def note(start, duration, track="r", pitch=60, **kw):
    return EnsembleNote(track=track, pitch=pitch, start=start, duration=duration, **kw)


def schedule(*bars):
    tracks = [
        Track(id="r", name="Right", family="piano"),
        Track(id="l", name="Left", family="piano"),
        Track(id="s", name="Strings", family="strings"),
    ]
    return plan(EnsembleScore(tracks=tracks, bars=list(bars)))


def test_independent_playback_probe():
    result = playback()
    assert result["exact"]["matched"] == 5
    assert result["exact"]["f1"] == 1
    assert result["duration_preserved"]


def test_recording_alignment_odd_eighth_and_early_attack():
    bar = Measure(
        start=2,
        end=4.5,
        meter="5/8",
        swing=0.75,
        notes=[note(2, 0.5), note(1, 0.5, offset=-0.5, cents=15, velocity=42, technique="legato")],
    )
    result = schedule(bar, Measure(start=4.5, end=6))
    assert result["duration"] == 6
    first, last = result["events"]
    assert first == dict(
        track="r", pitch=60, start=2.75, end=3.75, velocity=42, cents=15, technique="legato"
    )
    assert (last["start"], last["end"]) == (4, 4.5)
    assert schedule(Measure()) == {"duration": 2, "events": []}


def test_explicit_pedal_overlaps_and_touches_across_hands_and_bars():
    a = Measure(
        notes=[
            note(1, 3, "l", technique=" Pedal "),
            note(1.5, 0.5),
            note(1.5, 0.5, "s"),
            note(2, 1, technique="pedal"),
        ]
    )
    b = Measure(
        start=2,
        end=4,
        notes=[
            note(0, 1, technique="pedal"),
            note(1, 2, "l", technique="possible pedal"),
            note(1.5, 0.5),
        ],
    )
    assert [e["end"] for e in schedule(a, b)["events"]] == [2.5, 2.5, 1, 2.5, 2.5, 3.5, 3]


def test_unison_ties_match_one_to_one_in_a_lane_without_losing_repeats():
    bar = Measure(
        notes=[
            note(0, 1, tie=True, velocity=62),
            note(0, 1, tie=True, velocity=32),
            note(1, 1, cents=25),
            note(1, 1, voice=2),
            note(1, 1, tie=True),
            note(1, 1),
            note(2, 1),
            note(3, 0.5, tie=True),
        ]
    )
    events = schedule(bar)["events"]
    assert [(e["velocity"], e["end"]) for e in events] == [
        (62, 1.5),
        (32, 1),
        (80, 1),
        (80, 1),
        (80, 1.75),
    ]
