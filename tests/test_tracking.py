import numpy as np

from analysis.accuracy.probes import held_tone
from server import audio


def test_held_notes_one_attack():
    for cents in (0, 90):
        p = held_tone(cents)
        assert (p["attacks"], p["rests_in_64_slots"], p["tie_elements"]) == (1, 0, 14)


def test_reattacks_and_stored_curve(tmp_path):
    sr = audio.SR
    t = np.arange(4 * sr) / sr
    y = (0.4 * np.sin(t * 2 * np.pi * 440) * (t % 0.5 > 0.05)).astype("float32")
    v = audio.predict(y, 440, lambda *_: None, 0, 1)
    bars = audio.quantize((v[0] * 0, v[1] * 0, v[2]), v, 4, 8, 0.125, 1, "A major")
    assert sum(n.p == "A4" and not n.tie for b in bars for n in b.parts[0]) == 8
    audio.tracking.archive(tmp_path, v, v)
    with np.load(tmp_path / "evidence.npz") as file:
        assert file["contour"].shape[0] == 4
        assert file["singing"].shape[1] == 8


def test_tuning_hypotheses():
    from server.grid_preview import suggest

    sr = audio.SR
    t = np.arange(4 * sr) / sr
    y = (0.4 * np.sin(t * 2 * np.pi * 415) * (t % 0.5 > 0.05)).astype("float32")
    result = suggest(y, sr)
    assert 415 in result["tuning"] and result["tempi"]
