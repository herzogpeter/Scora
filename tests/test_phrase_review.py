import asyncio
import json
import wave
from contextlib import asynccontextmanager
from itertools import combinations

import pytest
from pydantic import ValidationError

from server import codex
from server import phrase_review as p
from server.ensemble import EnsembleNote, EnsembleScore, Measure, Track


def request():
    def note(name, start, **kw):
        return EnsembleNote(id=name, track="fl", pitch=70, start=start, duration=1, **kw)

    return p.Request(
        index=1,
        count=2,
        score=EnsembleScore(
            audio=True,
            title="secret_title",
            tracks=[
                Track(id="fl", name="secret_name", low=60, high=91),
                Track(id="ob", name="Oboe", low=58, high=87),
                Track(id="kit", name="Drums", family="drums"),
            ],
            bars=[
                Measure(notes=[note("outside", 3, tie=True)]),
                Measure(
                    start=2,
                    end=4,
                    section="secret_section",
                    notes=[
                        note("incoming", 0),
                        note("pin", 1, locked=True),
                        note("word", 2, lyric="secret_word"),
                        note("split", 3),
                        EnsembleNote(id="drum", track="kit", pitch=38, start=1, duration=0.5),
                    ],
                ),
                Measure(
                    start=4,
                    end=6,
                    notes=[
                        note("first", 0),
                        note("second", 1),
                        note("false", 2),
                        note("out", 3, tie=True),
                    ],
                ),
                Measure(start=6, end=8, notes=[note("next", 0)]),
            ],
        ),
    )


def add(**kw):
    return dict(dict(bar=2, track="ob", pitch=64, voice=1, start=0, duration=1), **kw)


def group(remove=(), *notes):
    return dict(reason="Clear release", remove=list(remove), add=list(notes))


def validate(req, *groups):
    return p.validate(req, p.Result(heard=True, summary="OK", groups=list(groups)))["groups"]


def test_arbitrary_subsets_are_safe():
    req = request()
    old = req.score.model_dump()
    groups = validate(
        req,
        group(
            ["split"], add(bar=1, start=3, duration=0.5), add(bar=1, start=3.5, duration=0.5, pitch=65)
        ),
        group(["first", "second"], add(duration=2, voice=2)),
        group(["false"]),
        group([], add(bar=1, start=2)),
    )
    assert len(groups) == 4 and all(n["note"]["locked"] for g in groups for n in g["add"])
    for size in range(len(groups) + 1):
        for chosen in combinations(groups, size):
            data = req.score.model_dump()
            for g in chosen:
                for bar in data["bars"]:
                    bar["notes"] = [n for n in bar["notes"] if n["id"] not in g["remove"]]
                for a in g["add"]:
                    data["bars"][a["bar"]]["notes"].append(a["note"])
            EnsembleScore.model_validate(data)
    assert req.score.model_dump() == old


def test_atomic_conflicts_range_and_protection():
    req = request()
    unsafe = [group([name]) for name in ("outside", "incoming", "pin", "word", "drum", "out", "next")]
    unsafe += [
        group(["first"], add(), add(**kw))
        for kw in (
            {},
            dict(voice=2),
            dict(voice=129),
            dict(track="kit"),
            dict(track="unknown"),
            dict(bar=0),
            dict(bar=3),
            dict(start=3.51),
            dict(start=-1),
            dict(duration=0),
            dict(pitch=49),
        )
    ]
    assert not validate(
        req, *unsafe, group(["first"], add(track="fl", pitch=70)), group(["first", "first"]), group()
    )
    valid = validate(
        req,
        group(["first"]),
        group(["first"], add()),
        group([], add(track="fl", pitch=70)),
        group([], add()),
        group([], add(start=0.5, pitch=68)),
        group([], add()),
    )
    assert len(valid) == 2 and valid[0]["remove"] == ["first"] and valid[1]["add"][0]["bar"] == 2


def test_invalid_excerpt_and_model_reply():
    req = request()
    for k in (0, 4, 9, True):
        with pytest.raises(ValidationError):
            p.Request(index=1, count=k, score=req.score)
    with pytest.raises(codex.ReviewError):
        p.validate(req, p.Result(heard=False, summary="", groups=[]))
    for kw in (dict(locked=False), dict(pitch="70"), dict(id="inject"), dict(duration=float("nan"))):
        with pytest.raises(ValidationError):
            validate(req, group([], add(**kw)))
    req.score.bars[-1].end = 39
    with pytest.raises(ValidationError):
        p.Request(index=1, count=3, score=req.score)


def test_opt_in_excerpt_and_schema(tmp_path, monkeypatch):
    req = request()
    with wave.open(str(tmp_path / "audio.wav"), "wb") as f:
        f.setparams((1, 2, 22050, 0, "NONE", "NONE"))
        f.writeframes(bytes(8 * 22050 * 2))

    class Fake:
        async def start(self, folder, instructions):
            return "fake"

        async def generate(self, thread, inputs, schema):
            data = inputs[0]["text"]
            assert not any(
                k in data for k in ("outside", "next", "secret", "kit", "lyric", req.score.id)
            )
            assert [b["bar"] for b in json.loads(data)["bars"]] == [1, 2]
            assert len(inputs) == 2 and inputs[1]["type"] == "localAudio"
            with wave.open(inputs[1]["path"]) as f:
                assert f.getnframes() == 4 * 22050
            for model in [schema, *schema["$defs"].values()]:
                assert model["additionalProperties"] is False
                assert set(model["required"]) == set(model["properties"])
            return json.dumps(dict(summary="OK", heard=True, groups=[group([], add())]))

    @asynccontextmanager
    async def fake():
        yield Fake(), tmp_path, True

    monkeypatch.setattr(codex, "connection", fake)
    result = asyncio.run(p.review(req, tmp_path))
    assert result["groups"][0]["add"][0]["note"]["track"] == "ob"

    async def malformed(*args):
        return '{"heard":true,"groups":['

    monkeypatch.setattr(Fake, "generate", malformed)
    with pytest.raises(codex.ReviewError):
        asyncio.run(p.review(req, tmp_path))
    assert not validate(req, group([], add(start=1e308, duration=1e308)))


def test_route_requires_deliberate_same_origin_review(monkeypatch, tmp_path):
    from fastapi.testclient import TestClient

    from server import phrase_review, studio
    from server.main import app

    calls = []

    async def substitute(payload, folder):
        calls.append((folder, payload.index, payload.count))
        return {"summary": "No changes.", "groups": []}

    monkeypatch.setattr(studio, "directory", lambda pid: tmp_path)
    monkeypatch.setattr(phrase_review, "review", substitute)
    client = TestClient(app)
    target = "/api/ensemble/phrases"
    payload = request()
    body = payload.model_dump()
    headers = {"x-scora-review": "1"}
    assert client.post(target, json=body).status_code == 403
    assert (
        client.post(target, json=body, headers={**headers, "sec-fetch-site": "cross-site"}).status_code
        == 403
    )
    assert not calls
    assert client.post(target, json=body, headers=headers).json()["groups"] == []
    assert calls == [(tmp_path, payload.index, payload.count)]
