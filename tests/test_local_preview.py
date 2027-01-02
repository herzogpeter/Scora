"""Bounded Local tests with real decoding, notation and rendering, no live model."""

from io import BytesIO

import numpy as np
from fastapi.testclient import TestClient
from scipy.io import wavfile

from server import audio, recognition, recordings
from server.main import app
from server.performance import Hit


def test_local_sample_is_timed_and_ephemeral(tmp_path, monkeypatch):
    monkeypatch.setattr(audio, "DATA", tmp_path)
    monkeypatch.setattr(recordings, "jobs", {})
    monkeypatch.setattr(recordings, "samples", {})
    monkeypatch.setattr(recordings.worker, "submit", lambda fn, *args: fn(*args))

    def detect(y, profile, tuning, *args):
        assert profile == "solo" and tuning == 442 and len(y) == audio.SR * 1.5
        return [Hit(0.25, 1.5, 69, "solo", 0.49)]

    monkeypatch.setattr(recognition, "recognize", detect)
    clip = BytesIO()
    y = np.sin(2 * np.pi * 442 * np.arange(2 * audio.SR) / audio.SR)
    y[: audio.SR // 2] = 0
    audio.save_wav(clip, y)
    files = {"file": ("probe.wav", clip.getvalue(), "audio/wav")}
    data = dict(profile="solo", bpm=120, meter="2/4", tuning=442, clip_start=0.5, clip_end=20.5)
    client = TestClient(app)
    url = "/api/ensemble/"

    def submit(**extra):
        response = client.post(url + "import", data={**data, **extra}, files=files)
        assert response.status_code == 200
        return url + "jobs/" + response.json()["id"]

    # Normal imports still require an interval entirely within the recording.
    assert "entirely inside" in client.get(submit()).json()["error"]
    job = submit(test=True)
    result = client.get(job).json()
    assert result["percent"] == 100 and "score" not in result
    # A tied continuation is one sounding event.
    assert result["sample"] == dict(duration=1.5, notes=1, flagged=1)
    for kind in ("original", "draft"):
        response = client.get(job + "/listen/" + kind)
        assert response.headers["cache-control"] == "no-store"
        assert response.headers["content-type"] == "audio/wav"
        sr, signal = wavfile.read(BytesIO(response.content))
        assert sr == audio.SR and len(signal) == 1.5 * sr
        assert np.any(signal[sr:]) and np.any(signal[: sr // 4]) == (kind == "original")
    assert client.get(job + "/listen/upload").status_code == 404
    assert (
        client.get(job + "/listen/draft", headers={"sec-fetch-site": "cross-site"}).status_code == 403
    )
    assert not list(tmp_path.iterdir())


def test_local_sample_requires_bounded_excerpt():
    client = TestClient(app)
    for end in (0, 0.2, 20.1):
        response = client.post(
            "/api/ensemble/import",
            data=dict(profile="solo", test=True, clip_end=end),
            files={"file": ("unused.wav", b"unused")},
        )
        assert response.status_code == 422


def test_test_clip_allows_a_resting_part_but_requires_audible_mix(tmp_path, monkeypatch):
    import pytest

    stream = BytesIO()
    audio.save_wav(stream, np.zeros(audio.SR))
    (tmp_path / "upload").write_bytes(stream.getvalue())
    with pytest.raises(ValueError, match="No audible signal"):
        recordings.pcm(tmp_path, selection=(0, 1), test=True)
    y, _ = recordings.pcm(tmp_path, selection=(0, 1), test=True, stem=True)
    monkeypatch.setattr(audio, "predict", lambda *args: pytest.fail("Skip resting parts"))
    roster = recognition.instrumentation("solo")
    assert recognition.separate_tracks(lambda track: y, roster, 440, len(y), None, None) == []
