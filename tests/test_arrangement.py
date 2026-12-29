import pytest
from fastapi.testclient import TestClient

from server.arrangement import Arrangement, arrange
from server.ensemble import EnsembleNote, EnsembleScore, Measure, Track
from server.main import app


def example():
    return EnsembleScore(
        tracks=[Track(id="one", name="One")],
        bars=[Measure(start=i * 2, end=(i + 1) * 2) for i in range(3)],
    )


def note(pitch=60, **kwargs):
    return EnsembleNote(track="one", pitch=pitch, **kwargs)


def apply(score, first=1, last=1, **kwargs):
    return arrange(Arrangement(score=score, first=first, last=last, **kwargs))


def test_meter_tempo_and_recorded_anchor():
    p = example()
    result = apply(p, first=2, last=2, bpm=60, meter="11/8", key="F minor", swing=0.64)
    assert [b.end for b in result.bars] == [2, 7.5, 9.5]
    assert result.bars[2].start == 7.5 and result.bars[2].bpm == 120
    assert p.bars[1].end == 4
    p.audio = True
    result = apply(p, bpm=96, meter="3/4")
    assert [b.end for b in result.bars] == [2, 4, 6]


def test_light_snap_and_tuplets():
    p = example()
    p.bars[0].notes = [note(start=0.41, duration=0.59), note(61, start=0.48, duration=0.2, locked=True)]
    n = apply(p, subdivision=2, strength=0.5).bars[0].notes[0]
    assert n.start == pytest.approx(0.455) and n.duration == pytest.approx(0.545)
    a, b = apply(p, subdivision=5).bars[0].notes
    assert a.start == 0.4 and a.tuplet == 5 and b.start == 0.48
    assert apply(p, subdivision=4, strength=0) == p


def test_guard_ties_bad_ranges_and_no_truncation():
    p = example()
    p.bars[0].notes = [note(start=3.5, duration=0.5, tie=True)]
    p.bars[1].notes = [note(start=0, duration=0.43)]
    assert apply(p, last=2, subdivision=1) == p
    for invalid in [dict(last=4), dict(meter="3/4"), dict(meter="14/8"), dict(infer=True, chords=[])]:
        with pytest.raises(ValueError):
            apply(p, **invalid)
    r = TestClient(app).post(
        "/api/ensemble/arrange", json=dict(score=p.model_dump(), first=1, last=1, meter="12/9")
    )
    assert r.status_code == 422


def test_annotations():
    p = apply(
        example(),
        last=2,
        section="Bridge",
        chords=[dict(start=1, symbol="Em7"), dict(start=0, symbol="G")],
    )
    assert p.bars[0].section == "Bridge" and not p.bars[1].section
    assert [c.symbol for c in p.bars[0].chords] == ["G", "Em7"] and not p.bars[1].chords
