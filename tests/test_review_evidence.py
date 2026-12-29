import numpy as np

from server.review_evidence import contextual
from server.study import study
from server.ultra import ReviewRequest


def test_export_only_opted_in_audio_and_inside_bounds(tmp_path):
    p = study()
    req = ReviewRequest(project=p, index=1)
    a = p.starts[1]
    np.savez(
        tmp_path / "evidence.npz",
        singing=np.array(
            [[t, t + 0.1, 69, 0.8, 0.7, 69, 65, 61] for t in [0, a + 0.5, p.starts[2] + 1]]
        ),
    )
    assert "singing" not in contextual(req, tmp_path)
    req.audio = True
    records = contextual(req, tmp_path)["singing"]
    assert len(records) == 1
    assert records[0]["onset_s"] == 0.5 and records[0]["bar"] == 2


def test_group_votes_leave_out_target_and_pins():
    p = study()
    p.bars[2] = p.bars[1].model_copy(deep=True)
    p.bars[2].parts[0][0].p = "F6"
    req = ReviewRequest(project=p, index=1)
    assert any(x["alternative"] == "F6" for x in contextual(req)["repeat_hints"])
    p.bars[1].parts[0][0].locked = True
    assert not any(x["alternative"] == "F6" for x in contextual(req)["repeat_hints"])
