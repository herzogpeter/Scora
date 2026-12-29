import numpy as np
import pytest

from server.music import Bar, Note, Project
from server.score_alignment import SR, align_score


def score(n=3):
    bars = [
        Bar(parts=[[Note(p=name, d=8)], *[[Note(p="R", d=8)] for _ in range(3)]])
        for name in ["A4", "F4", "B4"][:n]
    ]
    return Project(
        id="study",
        title="Alignment",
        key="C major",
        meter="2/4",
        bpm=120,
        tuning=440,
        bars=bars,
        duration=n,
        starts=list(range(n + 1)),
    )


def tone(hz, d):
    return np.sin(2 * np.pi * hz * np.arange(round(SR * d)) / SR).astype("float32")


def recording():
    return np.concatenate(
        [tone(0, 0.5), tone(440, 0.72), tone(349.228, 1.5), tone(493.88, 1.0), tone(0, 0.35)]
    )


def test_variable_tempo_and_lead_in():
    p = score()
    saved = p.model_dump()
    q = align_score(p, recording())
    assert q.starts == pytest.approx([0.5, 1.22, 2.72, 3.72], abs=0.075)
    assert q.duration == pytest.approx(4.07, abs=0.001)
    assert p.model_dump() == saved
    assert all(len(b.pulse) == 1 and 0 < b.pulse[0] < 1 for b in q.bars)
    assert [b.parts for b in p.bars] == [b.parts for b in q.bars]


def test_anchors_override_recorded_edges_and_interior():
    p = score()
    q = align_score(p, recording(), {1: 0.1, 2: 1.37, 4: 3.94})
    assert q.starts[0] == 0.1
    assert q.starts[1] == 1.37
    assert q.starts[-1] == 3.94
    assert min(np.diff(q.starts)) >= 0.1


def test_silence_uses_interpolation_between_anchors():
    p = score()
    q = align_score(p, np.zeros(6 * SR), {2: 2.5, 4: 5.5})
    assert q.starts == pytest.approx([0, 2.5, 4, 5.5])
    assert all(b.pulse == pytest.approx([0.5]) for b in q.bars)


def test_intra_bar_warp():
    p = score(1)
    p.bars[0].parts[0] = [Note(p="A4", d=4), Note(p="F4", d=4)]
    q = align_score(p, np.concatenate([tone(440, 0.35), tone(349.228, 0.65)]))
    assert q.bars[0].pulse == pytest.approx([0.35], abs=0.05)


def test_pickup_uses_pre_roll_and_preserves_notation():
    p = score(2)
    p.bars[0].parts[0] = [Note(p="R", d=4), Note(p="A4", d=4)]
    p.bars[0].pickup = 4
    q = align_score(p, np.concatenate([tone(0, 0.5), tone(440, 0.5), tone(349.228, 1.0)]))
    assert q.starts == pytest.approx([0.0, 1.0, 2.0], abs=0.05)
    assert q.bars[0].pulse == pytest.approx([0.5], abs=0.04)
    assert q.bars[0].pickup == 4


@pytest.mark.parametrize(
    "anchors", [{0: 1}, {5: 1}, {1: -0.2}, {3: 8}, {1: 2, 2: 1}, {2: 2, 3: 2.01}, {1: float("nan")}]
)
def test_bad_anchors(anchors):
    with pytest.raises(ValueError, match="Anchor"):
        align_score(score(), recording(), anchors)


def test_pad_is_inside_manually_anchored_pickup():
    p = score(2)
    p.bars[0].parts[0] = [Note(p="R", d=4), Note(p="A4", d=4)]
    p.bars[0].pickup = 4
    q = align_score(
        p, np.concatenate([tone(0, 0.5), tone(440, 0.5), tone(349.228, 1.0)]), {1: 0.2, 2: 1.0}
    )
    assert q.starts[0] == 0.2
    assert q.bars[0].pulse == pytest.approx([0.375], abs=0.04)


def test_inputs_are_bounded():
    with pytest.raises(ValueError, match="mono"):
        align_score(score(), np.zeros((SR, 2)))
    bad = recording()
    bad[440] = np.nan
    with pytest.raises(ValueError, match="Invalid"):
        align_score(score(), bad)
