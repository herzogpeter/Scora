import numpy as np
from fastapi.testclient import TestClient

from analysis.accuracy.genre_cases import PROBES, fixture
from server import audio, studio
from server.ensemble import EnsembleNote, EnsembleScore, Measure
from server.frets import positions
from server.main import app
from server.percussion import drums
from server.profiles import tracks
from server.stems import isolate


def test_transients_distinguish_kick_snare_hat():
    y, _ = fixture(PROBES["rock"])
    hits = drums(y)
    for i, kind in enumerate((36, 38, 42)):
        lane = [h.pitch for h in hits if i * 2 + 0.1 < h.start < (i + 1) * 2 - 0.1]
        assert lane == [kind] * 3
    assert not drums(np.zeros(500))


def test_guitar_chord_preserves_strings():
    p = EnsembleScore(
        tracks=tracks("rock"),
        bars=[
            Measure(
                notes=[EnsembleNote(start=0, duration=1, track="eg", pitch=m) for m in (52, 59, 64)]
            )
        ],
    )
    positions(p.bars, p.tracks)
    assert len({n.string for n in p.bars[0].notes}) == 3
    assert EnsembleScore.model_validate_json(p.model_dump_json()) == p


def test_stems_preserve_clock_and_source_boundary(tmp_path, monkeypatch):
    class Split:
        def run(self, names, inputs):
            return [np.stack([inputs["mix"] * w for w in [0.1, 0.2, 0.3, 0.4]], axis=1)]

    monkeypatch.setattr(audio, "onnx", lambda *_: Split())
    y = np.sin(np.arange(181000) * 0.2).astype("float32")
    a = isolate(y, None, lambda *_: None)
    assert list(a) == ["drums", "bass", "other", "vocals"]
    assert np.max(abs(sum(a.values())[500:-500] - y[500:-500])) < 0.015
    monkeypatch.setattr(audio, "DATA", tmp_path)
    for name in ["audio", *a]:
        audio.save_wav(tmp_path / (name + ".wav"), y)
    p = studio.create(EnsembleScore(tracks=tracks("rock"), bars=[Measure()]), tmp_path)
    c = TestClient(app)
    files = c.get("/api/ensemble/sources/" + p.id).json()
    assert files == ["audio.wav", "drums.wav", "bass.wav", "other.wav", "vocals.wav"]
    for name in files:
        assert c.get(f"/api/ensemble/media/{p.id}/{name}").content.startswith(b"RIFF")
