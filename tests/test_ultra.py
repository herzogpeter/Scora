"""Model tests never start a live Codex turn."""

import asyncio
import json
import wave
from contextlib import asynccontextmanager
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from server import codex, main, ultra
from server.study import study

FIX = {
    "rule": "figures",
    "tick": 8,
    "advice": "Check the third and fifth.",
    "figure": "5/3",
    "pitch": None,
    "part": None,
}


def result(*items):
    return json.dumps({"summary": "Check the continuo.", "suggestions": list(items)})


def request(i=8, audio=False):
    p = study()
    p.title = "Private title"
    p.video = "abcdefghijk"
    p.model = "Private source"
    return ultra.ReviewRequest(project=p, index=i, audio=audio)


@pytest.mark.parametrize(("index", "visible"), [(0, [1, 2]), (8, [8, 9, 10]), (23, [23, 24])])
def test_model_payload_is_scoped(index, visible):
    req = request(index)
    text = ultra.context(req)
    data = json.loads(text)
    assert data["target_bar"] == index + 1
    assert [b["number"] for b in data["bars"]] == visible
    assert all(
        secret not in text
        for secret in (req.project.title, req.project.video, req.project.model, "audio.wav", "starts")
    )
    assert data["audio_attached"] is False
    if index == 8:
        assert data["checks"][0]["rule"] == "figures"


def test_validate_edits():
    req = request()
    pitch = FIX | {"figure": None, "tick": 0, "part": 1, "pitch": "B4"}
    assert len(ultra.validate_review(result(FIX, pitch), req).suggestions) == 2
    for override in (
        {"rule": "bogus"},
        {"tick": 16},
        {"figure": "2#3"},
        {"figure": "6"},
        {"pitch": "A4", "part": 0},
        {"pitch": "B4", "figure": None},
        {"pitch": "B4", "figure": None, "part": 0, "tick": 1},
        {"figure": None, "pitch": "H5", "part": 0},
        {"tick": True},
    ):
        with pytest.raises(codex.ReviewError):
            ultra.validate_review(result(FIX | override), req)
    with pytest.raises(codex.ReviewError):
        ultra.validate_review(result(FIX, FIX), req)
    with pytest.raises(ValidationError):
        request(-1)
    with pytest.raises(ValidationError):
        request(24)


def test_clip_includes_target_bar_only(tmp_path):
    req = request(1, True)
    req.project.starts[:3] = [0, 1, 2]
    original = tmp_path / "audio.wav"
    with wave.open(str(original), "wb") as output:
        output.setparams((1, 2, 8000, 0, "NONE", ""))
        output.writeframes(b"aa" * 8000 + b"bb" * 8000 + b"cc" * 8000 * 30)
    picked = tmp_path / "selected.wav"
    ultra.write_excerpt(original, picked, req)
    with wave.open(str(picked), "rb") as check:
        assert check.readframes(30000) == b"bb" * 8000
    req.project.starts[2] = 32
    with pytest.raises(codex.ReviewError):
        ultra.write_excerpt(original, picked, req)
    # The final measure can extend past the recording. Count only actual audio.
    req.project.starts[1:3] = [31, 65]
    ultra.write_excerpt(original, picked, req)
    with wave.open(str(picked), "rb") as check:
        assert check.getnframes() == 8000


def test_optional_audio_sent_to_codex(tmp_path, monkeypatch):
    req = request(1, True)
    req.project.starts[:3] = [0, 1, 2]
    with wave.open(str(tmp_path / "audio.wav"), "wb") as output:
        output.setparams((1, 2, 8000, 0, "NONE", ""))
        output.writeframes(b"aa" * 8000 + b"bb" * 8000 + b"cc" * 8000)

    class Client:
        async def start(self, folder, instructions):
            return "review"

        async def generate(self, thread, inputs, schema):
            assert json.loads(inputs[0]["text"])["audio_attached"]
            assert inputs[1]["type"] == "localAudio"
            with wave.open(inputs[1]["path"], "rb") as audio:
                assert audio.readframes(30000) == b"bb" * 8000
            return result()

    @asynccontextmanager
    async def connection():
        yield Client(), tmp_path, True

    monkeypatch.setattr(ultra, "connection", connection)
    assert asyncio.run(ultra.review(req, tmp_path)).suggestions == []


class Peer:
    """In-memory stdio peer for the app-server protocol."""

    def __init__(self, effort="ultra", supported=True):
        self.stdout = self.stdin = self
        self.sent = []
        self.replies = []
        self.effort = effort
        self.supported = supported

    async def drain(self):
        pass

    async def readline(self):
        return json.dumps(self.replies.pop(0)).encode() + b"\n"

    def write(self, data):
        msg = json.loads(data)
        self.sent.append(msg)
        name = msg["method"]
        if name == "initialized":
            return
        if name == "initialize":
            response = {}
        elif name == "account/read":
            response = {"account": {"type": "chatgpt"}}
        elif name == "model/list":
            response = {
                "data": [
                    {
                        "model": "gpt-6.3-astra",
                        "supportedReasoningEfforts": [
                            {"reasoningEffort": "ultra" if self.supported else "max"}
                        ],
                        "inputModalities": ["audio", "text"],
                    }
                ]
            }
        elif name == "thread/start":
            response = {
                "thread": {"id": "abc"},
                "reasoningEffort": self.effort,
                "modelProvider": "openai",
                "model": "gpt-6.3-astra",
                "sandbox": {"type": "readOnly", "networkAccess": False},
            }
        elif name == "turn/start":
            response = {"turn": {"id": "turn"}}
            self.replies.extend(
                [
                    {
                        "method": "item/completed",
                        "params": {
                            "threadId": "abc",
                            "turnId": "turn",
                            "item": {
                                "type": "agentMessage",
                                "phase": "final_answer",
                                "text": result(FIX),
                            },
                        },
                    },
                    {
                        "method": "turn/completed",
                        "params": {"threadId": "abc", "turn": {"status": "completed", "id": "turn"}},
                    },
                ]
            )
        else:
            raise AssertionError(name)
        self.replies.append({"id": msg["id"], "result": response})


def test_real_protocol_shape_and_consent(tmp_path, monkeypatch):
    peer = Peer()

    @asynccontextmanager
    async def connection():
        c = codex.Codex(peer)
        yield c, tmp_path, await c.connect()

    monkeypatch.setattr(ultra, "connection", connection)
    monkeypatch.setattr(main, "DATA", tmp_path)
    folder = tmp_path / "study"
    folder.mkdir()
    project = folder / "project.json"
    project.write_text("unchanged")
    client = TestClient(main.app)
    body = request().model_dump()
    assert client.post("/api/ultra/review", json=body).status_code == 403
    headers = {"X-Scora-Review": "1"}
    assert (
        client.post(
            "/api/ultra/review", headers=headers | {"Origin": "https://example.org"}, json=body
        ).status_code
        == 403
    )
    assert not peer.sent
    assert client.get("/api/ultra/status").json()["available"]
    assert not any(msg["method"] == "turn/start" for msg in peer.sent)
    res = client.post("/api/ultra/review", headers=headers, json=body)
    assert res.status_code == 200 and res.json()["suggestions"] == [FIX]
    assert project.read_text() == "unchanged"
    turn = peer.sent[-1]["params"]
    assert turn["model"] == "gpt-6.3-astra" and turn["effort"] == "ultra"
    assert len(turn["input"]) == 1 and turn["input"][0]["type"] == "text"
    assert "Private" not in json.dumps(peer.sent)
    thread = peer.sent[-2]["params"]
    assert thread["ephemeral"] and thread["sandbox"] == "read-only"
    assert thread["config"]["model_reasoning_effort"] == "ultra"


def test_no_fallback():
    async def check():
        peer = Peer(supported=False)
        with pytest.raises(codex.ReviewError, match="unavailable"):
            await codex.Codex(peer).connect()
        peer = Peer(effort="max")
        with pytest.raises(codex.ReviewError, match="unavailable"):
            await codex.Codex(peer).start(Path("/tmp"), "test")
        assert not any(m["method"] == "turn/start" for m in peer.sent)

    asyncio.run(check())


def test_unavailable_status(monkeypatch):
    def missing():
        raise codex.ReviewError(codex.MISSING)

    monkeypatch.setattr(codex, "executable", missing)
    assert asyncio.run(ultra.status()) == {"available": False, "audio": False, "message": codex.MISSING}


def test_range_context_and_validation():
    req = ultra.ReviewRequest(project=study(), index=8, last=9, audio=True)
    payload = json.loads(ultra.context(req))
    assert [b["number"] for b in payload["bars"]] == [8, 9, 10, 11]
    assert payload["last_bar"] == 10 and payload["target_bar"] == 9
    assert all(f["bar"] in (9, 10) for f in payload["checks"])
    second = FIX | {"bar": 10, "figure": "#3"}
    review = ultra.validate_review(result(FIX | {"bar": 9}, second), req)
    assert [s.bar for s in review.suggestions] == [9, 10]
    assert "bar" in ultra.output_schema()["$defs"]["Suggestion"]["required"]
    for bad in [FIX, FIX | {"bar": 8}, FIX | {"bar": 11}]:
        with pytest.raises(codex.ReviewError):
            ultra.validate_review(result(bad), req)
    for end in (7, 16, 24):
        with pytest.raises(ValidationError):
            ultra.ReviewRequest(project=study(), index=8, last=end)


def test_range_audio_boundaries(tmp_path):
    req = ultra.ReviewRequest(project=study(), index=1, last=2, audio=True)
    req.project.starts[:5] = [0, 1, 2, 3, 4]
    original = tmp_path / "audio.wav"
    with wave.open(str(original), "wb") as output:
        output.setparams((1, 2, 8000, 0, "NONE", ""))
        output.writeframes(b"aa" * 8000 + b"bb" * 8000 + b"cc" * 8000 + b"dd" * 8000)
    selected = tmp_path / "clip.wav"
    ultra.write_excerpt(original, selected, req)
    with wave.open(str(selected), "rb") as output:
        assert output.readframes(40000) == b"bb" * 8000 + b"cc" * 8000
