import numpy as np
import pytest

from server.ensemble import EnsembleNote, EnsembleScore, Measure
from server.ensemble_alignment import align, differences
from server.profiles import tracks
from server.score_alignment import SR


def note(pitch, start=0, duration=1, track="vn1", **kw):
    return EnsembleNote(pitch=pitch, start=start, duration=duration, track=track, **kw)


def score():
    return EnsembleScore(
        tracks=tracks("orchestra"),
        tuning=415,
        bars=[
            Measure(meter="2/4", start=i, end=i + 1, notes=[note(pitch, duration=2)])
            for i, pitch in enumerate([69, 65, 71])
        ],
    )


def signal():
    def tone(midi, t):
        hz = 415 * 2 ** ((midi - 69) / 12) if midi else 0
        return np.sin(2 * np.pi * hz * np.arange(round(SR * t)) / SR).astype(np.float32)

    return np.concatenate(
        [tone(0, 0.35), tone(69, 0.68), tone(65, 1.41), tone(71, 0.90), tone(0, 0.28)]
    )


def test_spectral_alignment_in_performance_order():
    p = score()
    prior = p.model_dump()
    q = align(p, signal())
    assert [b.start for b in q.bars] + [q.bars[-1].end] == pytest.approx(
        [0.35, 1.03, 2.44, 3.34], abs=0.07
    )
    assert all(len(b.pulses) == 1 for b in q.bars)
    assert p.model_dump() == prior
    assert EnsembleScore.model_validate(q.model_dump()) == q


def test_anchor_and_tempo_weighted_silence():
    p = score()
    p.bars[0].bpm = 60
    p.bars[1].meter = "6/8"
    q = align(p, np.zeros(6 * SR), {1: 0.5, 3: 4.0, 4: 5.5})
    assert [b.start for b in q.bars] == pytest.approx([0.5, 2.5, 4.0])
    assert q.bars[-1].end == 5.5
    assert q.bars[1].pulses == pytest.approx([i / 6 for i in range(1, 6)])
    q = align(score(), signal(), {1: 0.1, 2: 1.15, 4: 3.55})
    assert (q.bars[0].start, q.bars[0].end, q.bars[2].end) == (0.1, 1.15, 3.55)


@pytest.mark.parametrize(
    "anchors", [{0: 0.3}, {5: 1}, {1: -0.1}, {2: 3, 3: 2}, {3: float("nan")}, {1: True}]
)
def test_bad_anchors(anchors):
    with pytest.raises(ValueError, match="Anchor"):
        align(score(), signal(), anchors)


def test_compare_chords_timing_and_voices_without_desk_bias():
    a = score()
    b = a.model_copy(deep=True)
    b.bars[0].notes = [note(69, duration=2, track="vn2")]
    b.bars[1].notes = [note(66, start=0.25, duration=0.75, voice=2)]
    b.bars[2].notes = [note(71, duration=2, track="fl")]
    rows = differences(a, b)
    assert {r["kind"] for r in rows} == {"pitch", "timing", "duration", "staff", "voice"}
    assert len(rows) == 5
    for r in rows:
        assert r["bar"] == r["draft_bar"] == r["seconds"]
        assert r["expected"] == a.bars[r["bar"]].notes[0].id
        assert r["observed"] == b.bars[r["draft_bar"]].notes[0].id


def test_ties_and_extra_notes_across_nonmatching_bar_numbers():
    a = score()
    a.bars[0].notes[0].tie = True
    a.bars[1].notes = [note(69, duration=2)]
    b = EnsembleScore(
        tracks=a.tracks,
        tuning=415,
        bars=[
            Measure(notes=[note(69, duration=4), note(48, track="vc")]),
            Measure(
                start=2,
                end=3,
                meter="2/4",
                notes=[note(70, duration=0.125), note(71, start=0.125, duration=1.875)],
            ),
        ],
    )
    rows = differences(a, b)
    assert [r["kind"] for r in rows] == ["extra", "ornament"]
    assert rows[0]["expected"] is None
    assert rows[1]["draft_bar"] == 1 and rows[1]["bar"] == 2
    assert differences(b, a)[0]["kind"] == "missing"


def test_explicit_ornament_change_and_offsets():
    a = score()
    b = a.model_copy(deep=True)
    n = b.bars[0].notes[0]
    n.technique = "trill"
    n.offset = 0.5
    assert {r["kind"] for r in differences(a, b)} == {"timing", "duration", "ornament"}
    assert differences(b, b) == []


def test_invalid_audio_and_density_limits():
    with pytest.raises(ValueError, match="mono"):
        align(score(), np.zeros((SR, 2)))
    y = signal()
    y[10] = np.nan
    with pytest.raises(ValueError, match="Invalid"):
        align(score(), y)
    p = score()
    p.bars[0].notes *= 120_001
    with pytest.raises(ValueError, match="shorter"):
        align(p, signal())
