import numpy as np

from server import listen
from server.study import study
from server.vocal import panorama, soprano


def test_review_stem_and_rests(tmp_path):
    p = study()
    assert not listen.check(tmp_path, p)["available"]
    t = np.arange(0, p.duration, 0.01)
    np.savez(tmp_path / "evidence.npz", contour=[t, 69 + t * 0, t * 0 + 1, (t >= 2) * 0.1])
    p.bars[1].parts[0][0].p = "R"
    report = listen.check(tmp_path, p)
    assert "quiet" in report["findings"][0]["reason"]
    assert any(
        x["bar"] == 2 and x["alternative"] == "A4" and "rest" in x["reason"] for x in report["findings"]
    )


def test_simultaneous_instruments_do_not_fill_a_silent_stem():
    m = np.zeros((6, 88))
    m[:, [40, 45, 50]] = 0.8
    assert soprano(m, m * 0) == [None] * 6


def test_panning_preserves_left_and_right():
    sr = 22050
    y = np.sin(2 * np.pi * 440 * np.arange(sr) / sr)
    control = np.column_stack([y, y * 0.2])
    assert panorama(control, sr, np.array([0, 1]), 440)[0, 48] < -0.5
    assert panorama(control[:, ::-1], sr, np.array([0, 1]), 440)[0, 48] > 0.5
