"""First Listen plays saved snapshots only. No remote calls or live recordings."""

import json
from io import BytesIO

import numpy as np
import pytest
from fastapi.testclient import TestClient
from scipy.io import wavfile
from test_astra import draft, original, tone

from server import astra, audio, codex, listening, recognition, transcription
from server.main import app


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setattr(audio, "DATA", tmp_path)
    monkeypatch.setattr(codex, "connection", lambda: pytest.fail("Unexpected Codex connection"))
    return TestClient(app, base_url="http://127.0.0.1/api/ensemble/transcriptions/")


def test_settings_excerpt_is_bounded_and_preserves_options(client):
    options = dict(mode="studio", listeners=2, minutes=37, focus="rhythm", timbre=True)

    def prepare(end, test=True):
        settings = dict(profile="solo", start=1, end=end, options=options)
        return client.post(
            "prepare", files={"file": original()}, data={"settings": json.dumps(settings), "test": test}
        )

    assert prepare(None).status_code == 422
    assert prepare(21.01).status_code == 422
    assert prepare(21, False).status_code == 422  # ordinary excerpts still require an exact interval
    job = prepare(21).json()
    assert job["test"] and job["state"] == "ready" and job["offset"] == 1
    assert len(job["passages"]) == 1 and job["passages"][0]["end"] == 2  # only two seconds left
    assert job["options"].items() >= options.items()
    assert client.get(str(client.base_url)).json()[0]["test"]
    assert client.get(job["id"] + "/listen/0/0/original").status_code == 409


def test_listen_is_aligned_versioned_and_read_only(client):
    options = astra.Options(mode="meticulous", listeners=2, minutes=60)
    # The audio file already starts at the selection offset, and the second
    # passage is the only part of the fixture with a signal.
    job = listening.make("Test", "solo", options, recognition.instrumentation("solo"), 26, offset=80)
    job.state = "running"
    folder = transcription.root() / job.id
    folder.mkdir(parents=True)
    length = 13 * audio.SR
    source = np.zeros(length * 2, dtype=np.int16)
    source[length:] = np.arange(length, dtype=np.int16)
    wavfile.write(folder / "audio.wav", audio.SR, source)
    first, second = job.passages[1].readers
    initial = listening.Version(phase="draft", draft=astra.Draft(**draft()))
    first.versions.append(initial)
    job.save(folder)
    url = job.id + "/listen/"
    assert client.get(url + "1/0/draft").status_code == 409
    second.versions.append(initial)
    first.versions.append(
        listening.Version(phase="revise", draft=astra.Draft(**draft(notes=[tone(pitch=71)])))
    )
    job.save(folder)
    saved = (folder / "job.json").read_bytes()

    def play(path):
        response = client.get(url + path)
        assert response.status_code == 200
        assert response.headers["content-type"] == "audio/wav"
        assert response.headers["cache-control"] == "no-store"
        rate, data = wavfile.read(BytesIO(response.content))
        assert rate == audio.SR and len(data) == length
        return data

    np.testing.assert_array_equal(play("1/0/original"), source[length:])
    rendered = play("1/0/draft")
    assert not rendered[: round(0.25 * audio.SR)].any() and rendered.any()
    assert not np.array_equal(rendered, play("1/1/draft"))
    assert (folder / "job.json").read_bytes() == saved
    assert set(folder.iterdir()) == {folder / "audio.wav", folder / "job.json"}
    job.state = "paused"
    job.save(folder)
    np.testing.assert_array_equal(rendered, play("1/0/draft"))
    for path in ("-1/0/draft", "2/0/draft", "1/2/draft", "1/-1/original", "1/0/other"):
        assert client.get(url + path).status_code in (404, 422)
    assert client.get(url + "1/0/draft", headers={"sec-fetch-site": "cross-site"}).status_code == 403
