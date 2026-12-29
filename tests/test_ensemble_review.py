import json
import wave
from contextlib import asynccontextmanager

from fastapi.testclient import TestClient

from server import audio, codex, studio
from server import ensemble_review as er
from server.ensemble import EnsembleNote, EnsembleScore, Measure
from server.main import app
from server.profiles import tracks


def score():
    return EnsembleScore(
        profile="satb",
        title="private_name",
        tracks=tracks("satb"),
        bars=[
            Measure(),
            Measure(
                start=2,
                end=3,
                notes=[
                    EnsembleNote(
                        id="listen",
                        track="s",
                        pitch=71,
                        start=0,
                        duration=0.5,
                        confidence=0.3,
                        lyric="private_words",
                    ),
                    EnsembleNote(
                        id="pin",
                        track="b",
                        pitch=40,
                        start=1,
                        duration=0.5,
                        locked=True,
                        confidence=0.3,
                    ),
                    EnsembleNote(id="keep", track="a", pitch=61, start=2, duration=1, confidence=0.93),
                ],
            ),
        ],
        audio=True,
    )


def suggestion(**changes):
    return dict(
        dict(id="listen", track="a", pitch=66, start=0.25, duration=0.75, reason="attack alignment"),
        **changes,
    )


def test_safeguards():
    req = er.Request(score=score(), index=1)
    result = er.Result(
        heard=True,
        summary="uncertain",
        suggestions=[
            suggestion(**kwargs)
            for kwargs in [
                dict(id="pin"),
                dict(id="keep"),
                dict(start=4),
                dict(track="unknown"),
                dict(pitch=100),
                {},
                {},
            ]
        ],
    )
    out = er.validate(req, result)
    assert len(out["suggestions"]) == 1
    req.score.bars[1].notes[0].tie = True
    assert not er.validate(req, result)["suggestions"]


def test_opt_in_excerpt_and_no_write(tmp_path, monkeypatch):
    monkeypatch.setattr(audio, "DATA", tmp_path)
    with wave.open(str(tmp_path / "audio.wav"), "wb") as f:
        f.setparams((1, 2, 22050, 0, "NONE", "NONE"))
        f.writeframes(bytes(4 * 22050 * 2))
    p = studio.create(score(), tmp_path)

    class Fake:
        async def start(self, folder, instructions):
            return "fake"

        async def generate(self, thread, inputs, schema):
            assert len(inputs) == 2 and "private" not in inputs[0]["text"]
            assert json.loads(inputs[0]["text"])["targets"] == ["listen"]
            assert inputs[1]["type"] == "localAudio"
            with wave.open(inputs[1]["path"]) as f:
                assert f.getnframes() == 22050
            return json.dumps(dict(heard=True, summary="reviewed", suggestions=[suggestion()]))

    @asynccontextmanager
    async def fake():
        yield Fake(), tmp_path, True

    monkeypatch.setattr(codex, "connection", fake)
    c = TestClient(app)

    def call(**headers):
        return c.post("/api/ensemble/review", json=dict(score=p.model_dump(), index=1), headers=headers)

    assert call().status_code == 403
    assert call(**{"x-scora-review": "1", "sec-fetch-site": "cross-site"}).status_code == 403
    r = call(**{"x-scora-review": "1"})
    assert r.status_code == 200, r.text
    assert r.json()["suggestions"] == [suggestion()]
    assert studio.load(p.id) == p
