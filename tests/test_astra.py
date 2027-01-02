"""Offline acceptance fixtures. No installed Codex process, user data or service."""

import asyncio
import json
from contextlib import asynccontextmanager
from pathlib import Path

import numpy as np
import pytest
from scipy.io import wavfile

from server import astra, audio, codex, listening, recognition


def tone(**kw):
    return dict(
        dict(
            staff=0,
            voice=1,
            pitch=69,
            cents=0,
            velocity=80,
            start=0.25,
            end=0.75,
            carry=False,
            continues=False,
            uncertain=False,
        ),
        **kw,
    )


def draft(**kw):
    return dict(
        dict(
            heard=True,
            abstain=False,
            summary="Test",
            meter="4/4",
            key="C major",
            bpm=120,
            tuning=440,
            first=0,
            notes=[tone()],
        ),
        **kw,
    )


class Provider:
    last_tokens = 12
    supported = True
    blocked = False
    fail = None

    def __init__(self, root):
        self.root = root
        self.calls = []
        self.sessions = []
        self.connections = 0

    @asynccontextmanager
    async def connect(self):
        self.connections += 1
        directory = self.root / f"fake-{self.connections}"
        directory.mkdir()
        yield self, directory, self.supported

    async def check_allowance(self):
        if self.blocked:
            raise codex.ReviewError("Usage unavailable")

    async def start(self, root, instruction):
        assert "No external" in instruction
        self.sessions.append(root)
        return len(self.sessions)

    async def generate(self, thread, inputs, schema):
        assert schema["additionalProperties"] is False
        data = json.loads(inputs[0]["text"])
        self.calls.append((thread, data))
        for attachment in inputs[1:]:
            assert attachment["type"] == "localAudio"
            sr, x = wavfile.read(Path(attachment["path"]))
            assert sr == audio.SR and len(x) == round(data["seconds"] * sr)
            assert x.max() > 20
        if data["phase"] == "draft":
            assert len(inputs) == 2
            assert not set(data) & {"draft", "checks", "other_readings", "disagreements"}
        else:
            assert len(inputs) == 3
            assert "checks" in data
        if self.fail:
            result = await self.fail(thread, data)
            if result is not None:
                return result
        return json.dumps(
            draft(notes=[tone(pitch=70 if data["phase"] == "draft" and thread == 1 else 69)])
        )


@pytest.fixture
def provider(tmp_path, monkeypatch):
    monkeypatch.setattr(audio, "DATA", tmp_path / "projects")
    fake = Provider(tmp_path)
    monkeypatch.setattr(codex, "connection", fake.connect)

    def deny(*args, **kw):
        pytest.fail("No live Codex calls")

    monkeypatch.setattr(codex, "executable", deny)
    return fake


def job(tmp_path, mode="quick", listeners=1, **settings):
    opts = astra.Options(mode=mode, minutes=400, listeners=listeners, **settings)
    j = listening.make("Private title", "solo", opts, recognition.instrumentation("solo"), 2)
    audio.save_wav(
        tmp_path / "audio.wav", np.sin(2 * np.pi * 440 * np.arange(audio.SR * 2) / audio.SR) * 0.1
    )
    return j


@pytest.mark.parametrize(
    "mode,n,cap", [("quick", 1, 10), ("studio", 1, 40), ("studio", 2, 40), ("meticulous", 3, 60)]
)
def test_independent_audio_render_revise_and_convergence(tmp_path, provider, mode, n, cap):
    j = job(tmp_path, mode, n)

    async def verify(thread, data):
        assert "Private title" not in str(data)
        if data["phase"] != "draft":
            saved = json.loads((tmp_path / "job.json").read_text())
            assert all(r["versions"] for r in saved["passages"][0]["readers"])
            assert ("other_readings" in data) == (data["phase"] == "reconcile")

    provider.fail = verify
    asyncio.run(listening.Journal(j, tmp_path).run())
    assert j.state == "complete", j.message
    assert j.limits() == {"maximum": cap * n, "budget": cap * n, "per_reader": cap}
    assert len(provider.sessions) == n
    assert [i for i, _ in provider.calls[:n]] == list(range(1, n + 1))
    assert all(d["phase"] == "draft" for _, d in provider.calls[:n])
    readers = j.passages[0].readers
    assert readers[0].versions[0].draft.notes[0].pitch == 70
    assert readers[0].versions[-1].draft.notes[0].pitch == 69
    assert [r.calls for r in readers] == ([2] if mode == "quick" else [4] + [2] * (n - 1))
    assert readers[0].tokens == readers[0].calls * 12
    assert all(0 < r.seconds < cap * 60 for r in readers)
    assert provider.calls[-1][1]["phase"] == ("revise" if mode == "quick" else "reconcile")


def test_joins_preserve_duplicate_attacks_and_ties():
    tracks = recognition.instrumentation("solo")
    a = astra.Draft(
        **draft(notes=[tone(start=0, end=2, continues=True), tone(start=0.5, end=2, continues=True)])
    )
    b = astra.Draft(
        **draft(
            notes=[tone(start=0, end=1, carry=True), tone(start=0, end=1.5, carry=True), tone(start=0)]
        )
    )
    s = astra.notation([(0, 2, a), (2, 4, b)], tracks, "solo", "T")
    assert [(n["start"], n["end"]) for n in astra.plan(s)["events"]] == [(0, 3), (0.5, 3.5), (2, 2.75)]
    b.notes.pop(1)
    with pytest.raises(ValueError, match="join"):
        astra.notation([(0, 2, a), (2, 4, b)], tracks, "solo", "T")


@pytest.fixture
def client(provider):
    from fastapi.testclient import TestClient

    from server.main import app

    return TestClient(app, base_url="http://127.0.0.1/api/ensemble/transcriptions/")


def original():
    from io import BytesIO

    stream = BytesIO()
    x = np.zeros(3 * audio.SR, dtype=np.int16)
    x[audio.SR : 2 * audio.SR] = np.round(
        11000 * np.sin(2 * np.pi * 440 * np.arange(audio.SR) / audio.SR)
    )
    wavfile.write(stream, audio.SR, x)
    return ("Secret user.wav", stream.getvalue(), "audio/wav")


def prepare(client, opts=None, **kw):
    settings = dict(
        title="Private title",
        profile="solo",
        start=1,
        end=2,
        options=dict(mode="quick", minutes=10, listeners=1, **(opts or {})),
        **kw,
    )
    answer = client.post("prepare", files={"file": original()}, data={"settings": json.dumps(settings)})
    assert answer.status_code == 200, answer.text
    return answer.json()


def run(client, j, consent=True, **headers):
    return client.post(
        j["id"] + "/run",
        json={"consent": consent, "ticket": j["ticket"]},
        headers={"x-scora-listen": "1", **headers},
    )


def test_prepare_consent_export_resume_and_verification(client, provider):
    j = prepare(client)
    assert j["offset"] == 1 and j["passages"][0]["end"] == 1
    listing = str(client.base_url).rstrip("/")
    for url in (listing, listing + "/"):
        response = client.get(url, follow_redirects=False)
        assert response.status_code == 200
        assert response.json()[0]["id"] == j["id"]
    assert client.post(j["id"] + "/run", json=dict(ticket=j["ticket"], consent=True)).status_code == 403
    assert run(client, j, False).status_code == 403
    assert run(client, j, **{"sec-fetch-site": "cross-site"}).status_code == 403
    assert provider.connections == 0
    result = run(client, j)
    assert result.status_code == 200 and result.json()["state"] == "complete", result.text
    assert run(client, j).status_code == 409
    pid = j["id"]
    project = client.post(pid + "/open", json={}).json()
    assert project["bars"][0]["notes"][0]["pitch"] == 69, project
    assert project["audio"] and not project["captured"]
    assert client.post(pid + "/open", json={}).json() == project
    preview = client.post(pid + "/preview", json={"version": 0}).json()
    assert preview["bars"][0]["notes"][0]["pitch"] == 70
    root = str(client.base_url).split("transcriptions")[0]
    for fmt in ("mid", "musicxml"):
        assert client.post(root + "export/" + fmt, json=project).status_code == 200
    url = "verified/" + project["id"]
    assert client.post(url, json=dict(revision=1, bar=0, verified=True)).json()["bars"] == [0]
    project["bars"][0]["notes"][0]["locked"] = True
    saved = client.put(root + "scores/" + project["id"], json=project).json()
    assert client.get(url).json()["revision"] != saved["revision"]
    assert client.post(url, json=dict(revision=1, bar=0, verified=False)).status_code == 409
    rerun = client.post(
        "passage",
        json=dict(
            project=saved["id"], revision=saved["revision"], index=0, count=1, options=j["options"]
        ),
    ).json()
    assert run(client, rerun).json()["state"] == "complete"
    assert client.post(rerun["id"] + "/open", json={}).status_code == 409
    assert client.get(root + "scores/" + saved["id"]).json() == saved
    pending = client.post(
        "passage", json=dict(project=saved["id"], revision=2, index=0, count=1, options=j["options"])
    ).json()
    assert client.put(root + "scores/" + saved["id"], json=saved).status_code == 200
    assert run(client, pending).status_code == 409


@pytest.mark.parametrize("flag", ["blocked", "supported"])
def test_unavailable_does_not_submit_or_fallback(client, provider, flag):
    j = prepare(client)
    setattr(provider, flag, flag == "blocked")
    stopped = run(client, j).json()
    assert stopped["state"] == "paused" and not provider.calls
    assert run(client, j).status_code == 409
    setattr(provider, flag, flag != "blocked")
    assert run(client, stopped).json()["state"] == "complete"


def test_invalid_revision_keeps_draft_and_resumes(client, provider):
    j = prepare(client, {"guidance": {"bpm": {"use": "lock", "value": "120"}}})

    async def invalid(thread, data):
        if data["phase"] == "revise":
            return json.dumps(draft(bpm=90))

    provider.fail = invalid
    p = run(client, j).json()
    assert p["state"] == "paused" and "locked bpm" in p["message"]
    assert len(p["passages"][0]["readers"][0]["versions"]) == 1
    provider.fail = None
    assert run(client, p).json()["state"] == "complete"
    assert [d["phase"] for _, d in provider.calls] == ["draft", "revise", "revise"]


def test_locked_score_private_and_hint_filtered(client, provider):
    from server.ensemble import EnsembleNote, EnsembleScore, Measure

    tracks = recognition.instrumentation("solo")
    score = EnsembleScore(
        tracks=tracks,
        bars=[
            Measure(
                end=1,
                notes=[
                    EnsembleNote(
                        track=tracks[0].id, pitch=67, start=0, duration=2, lyric="unshared", locked=True
                    )
                ],
            )
        ],
    ).model_dump()
    for use in ("hint", "lock"):
        j = prepare(client, {"reference": use}, supplied=score)
        assert run(client, j).json()["state"] == "complete"
        for _, msg in provider.calls[-2:]:
            assert ("supplied_hint" in msg) == (use == "hint")
            assert "unshared" not in str(msg) and "Private title" not in str(msg)
        result = client.post(j["id"] + "/open", json={}).json()
        assert result["bars"] == score["bars"]


def test_stop_and_time_limits(tmp_path, provider):
    j = job(tmp_path)
    waiting = asyncio.Event()

    async def hang(thread, data):
        if data["phase"] != "draft":
            waiting.set()
            await asyncio.sleep(2)

    provider.fail = hang

    async def exercise():
        work = asyncio.create_task(listening.Journal(j, tmp_path).run())
        await asyncio.wait_for(waiting.wait(), 1)
        work.cancel()
        with pytest.raises(asyncio.CancelledError):
            await work
        assert j.state == "paused" and len(j.passages[0].readers[0].versions) == 1
        j.elapsed = 599.98
        await listening.Journal(j, tmp_path).run()
        assert j.state == "limit"
        reader = j.passages[0].readers[0]
        assert len(reader.versions) == 1
        j.elapsed = 0
        reader.seconds = 600
        calls = len(provider.calls)
        await listening.Journal(j, tmp_path).run()
        assert j.state == "limit" and len(provider.calls) == calls

    asyncio.run(exercise())


def test_local_excerpt_no_account_stop_and_save(client, provider, monkeypatch):
    from types import SimpleNamespace

    from server import recordings
    from server.ensemble import EnsembleNote, EnsembleScore, Measure

    pending = []
    monkeypatch.setattr(
        recordings, "worker", SimpleNamespace(submit=lambda fn, *args: pending.append((fn, args)))
    )
    monkeypatch.setattr(recordings, "jobs", {})
    monkeypatch.setattr(recordings, "stops", {})
    root = str(client.base_url).split("transcriptions")[0]

    def submit():
        reply = client.post(
            root + "import",
            files={"file": original()},
            data=dict(profile="solo", clip_start=1, clip_end=2),
        )
        assert reply.status_code == 200, reply.text
        return reply.json()["id"]

    def process():
        fn, args = pending.pop()
        fn(*args)

    pid = submit()
    assert client.post(root + f"jobs/{pid}/stop").json()["stopping"]
    process()
    assert "stopped" in client.get(root + f"jobs/{pid}").json()["error"]

    def decode(samples, **opts):
        assert len(samples) == audio.SR and np.max(samples) > 0.2
        tracks = recognition.instrumentation("solo")
        return EnsembleScore(
            tracks=tracks,
            bars=[
                Measure(end=1, notes=[EnsembleNote(track=tracks[0].id, pitch=69, start=0, duration=1)])
            ],
        )

    monkeypatch.setattr(recognition, "decode", decode)
    pid = submit()
    process()
    project = client.get(root + f"jobs/{pid}").json()["score"]
    assert project["audio"] and not provider.connections
    assert not client.get("").json()


def test_multi_passage_persistence_and_conflict(tmp_path, provider, monkeypatch):
    from server import transcription

    monkeypatch.setattr(astra, "WINDOW", 2)
    opts = astra.Options(mode="studio", minutes=100, listeners=2)
    j = listening.make("Long", "solo", opts, recognition.instrumentation("solo"), 4)
    assert [(p.start, p.end) for p in j.passages] == [(0, 2), (2, 4)]
    audio.save_wav(
        tmp_path / "audio.wav", np.sin(2 * np.pi * 440 * np.arange(audio.SR * 4) / audio.SR) * 0.1
    )

    async def fail(thread, data):
        if thread == 3:
            raise codex.ReviewError("Interrupted")

    provider.fail = fail
    asyncio.run(listening.Journal(j, tmp_path).run())
    assert j.passages[0].done and not j.passages[1].done
    old = j.passages[0].model_dump()
    j = listening.Job.model_validate_json((tmp_path / "job.json").read_bytes())
    provider.fail = None
    asyncio.run(listening.Journal(j, tmp_path).run())
    assert j.state == "complete"
    assert j.passages[0].model_dump() == old
    assert len(provider.sessions) == 5
    part = transcription.selected(j, transcription.Choice())
    assert [b.start for b in part.bars] == [0, 2]
    assert [e["start"] for e in astra.plan(part)["events"]] == [0.25, 2.25]
    j.passages[1].readers[0].versions[-1].draft.meter = "3/4"
    from fastapi import HTTPException

    with pytest.raises(HTTPException, match="clocks"):
        transcription.selected(j, transcription.Choice())


def test_structured_limits_locks_and_differences():
    from pydantic import ValidationError

    tracks = recognition.instrumentation("solo")
    for mode, listeners in [("local", 1), ("quick", 2), ("studio", 3), ("meticulous", 1)]:
        with pytest.raises(ValidationError):
            astra.Options(mode=mode, listeners=listeners, minutes=10)
    for name, value in [("first", "0.1"), ("tuning", "442"), ("meter", "6/8"), ("key", "F major")]:
        o = astra.Options(
            mode="quick", listeners=1, minutes=1, guidance={name: dict(use="lock", value=value)}
        )
        with pytest.raises(ValueError, match="locked"):
            astra.Draft(**draft()).check(o, tracks, 1, 0, 1)
    o = astra.Options(mode="quick", listeners=1, minutes=1)
    for d in (
        draft(heard=False),
        draft(abstain=True),
        draft(notes=[tone(end=1.2)]),
        draft(notes=[tone(staff=1)]),
        draft(notes=[tone(start=0.8)]),
        draft(notes=[tone(continues=True)]),
    ):
        with pytest.raises(ValueError):
            astra.Draft(**d).check(o, tracks, 1, 0, 1)
    with pytest.raises(ValueError):
        astra.windows(301)
    r = astra.disagreement(astra.Draft(**draft(notes=[tone(), tone()])), astra.Draft(**draft(bpm=60)))
    assert r["only_first"] == 1 and r["only_other"] == 0 and r["clocks"] == ["bpm"]
    assert r["examples"][0]["copies"] == 1


def test_usage_guard_and_turn_telemetry():
    c = codex.Codex(None)

    async def rpc(method, params):
        if method == "turn/start":
            return {"turn": {"id": "t"}}
        assert method == "account/rateLimits/read"
        return {"rateLimits": {"primary": {"usedPercent": 100}}}

    c.rpc = rpc
    with pytest.raises(codex.ReviewError, match="allowance"):
        asyncio.run(c.check_allowance())
    c.pending = [
        dict(method=name, params=dict(threadId="r", turnId="t", **kw))
        for name, kw in [
            ("thread/tokenUsage/updated", dict(tokenUsage=dict(last=dict(totalTokens=43)))),
            ("item/completed", dict(item=dict(type="agentMessage", text="answer"))),
            ("turn/completed", dict(turn=dict(id="t", status="completed"))),
        ]
    ]
    assert asyncio.run(c.generate("r", [], {})) == "answer"
    assert c.last_tokens == 43


def test_stop_endpoint_preserves_the_last_saved_version(client, provider):
    import threading
    from concurrent.futures import ThreadPoolExecutor

    from fastapi.testclient import TestClient

    arrived = threading.Event()

    async def wait(thread, data):
        if data["phase"] == "revise":
            arrived.set()
            await asyncio.sleep(4)

    provider.fail = wait
    j = prepare(client)
    # One private ASGI loop for both requests. No application startup hook.
    from fastapi import FastAPI

    from server.transcription import router

    isolated = FastAPI()
    isolated.include_router(router)
    with (
        TestClient(isolated, base_url=str(client.base_url)) as api,
        ThreadPoolExecutor(max_workers=1) as pool,
    ):
        result = pool.submit(run, api, j)
        assert arrived.wait(2)
        assert run(api, j).status_code == 409
        state = api.post(j["id"] + "/stop").json()
        assert state["state"] == "paused"
        assert len(state["passages"][0]["readers"][0]["versions"]) == 1
        assert result.result(timeout=1).json()["state"] == "paused"
    assert client.post(j["id"] + "/open", json={}).json()["bars"][0]["notes"][0]["pitch"] == 70


def test_browser_multipart_readings_stay_separate(client, provider):
    data = json.dumps(
        dict(
            title="Test take",
            profile="solo",
            start=1,
            end=2,
            options=dict(mode="studio", listeners=2, minutes=10),
        )
    )
    r = client.post(
        "prepare", files=dict(file=original(), settings=("options.json", data, "application/json"))
    )
    assert r.status_code == 200, r.text
    j = r.json()
    assert run(client, j).json()["state"] == "complete"
    original_reading = client.post(j["id"] + "/open", json=dict(passage=0, version=0)).json()
    latest = client.post(j["id"] + "/open", json={}).json()
    assert original_reading["id"] != latest["id"]
    assert original_reading["bars"][0]["notes"][0]["pitch"] == 70
    assert latest["bars"][0]["notes"][0]["pitch"] == 69
    assert client.get("?project=" + original_reading["id"]).json()[0]["id"] == j["id"]
    assert client.post(j["id"] + "/open", json=dict(passage=0, version=0)).json() == original_reading
    assert client.post(j["id"] + "/open", json=dict(reader=2)).status_code == 422
    assert provider.connections == 1


def test_clip_and_guide_secrecy_and_no_mode_fallback(client, provider):
    j = prepare(client, {"guidance": {"bpm": dict(use="hint", value="112")}})
    assert run(client, j).json()["state"] == "complete"
    sent = provider.calls[0][1]
    assert sent["guidance"] == {"bpm": {"use": "hint", "value": "112"}}
    assert "Secret" not in str(sent)
    assert set(sent) == {
        "phase",
        "seconds",
        "previous",
        "following",
        "guidance",
        "roster",
        "instruments",
        "focus",
    }
    sr, x = wavfile.read(provider.sessions[0] / "source.wav")
    assert len(x) == sr
    assert np.max(x[:500]) > 1000 and np.max(x[-500:]) > 1000
    for changes in [dict(end=4), dict(start=1, end=1.05), dict(end=301), dict(profile="invalid")]:
        data = dict(profile="solo", options=dict(mode="quick", listeners=1, minutes=1))
        r = client.post(
            "prepare", files=dict(file=original()), data=dict(settings=json.dumps({**data, **changes}))
        )
        assert r.status_code == 422
    assert provider.connections == 1


def test_repeated_session_identifier_never_receives_second_input(tmp_path, provider):
    j = job(tmp_path, "meticulous", 2)

    async def reused(*args):
        return 1

    provider.start = reused
    asyncio.run(listening.Journal(j, tmp_path).run())
    assert j.state == "paused" and "independent session" in j.message
    assert len(provider.calls) == 1
    assert len(j.passages[0].readers[0].versions) == 1
    assert not j.passages[0].readers[1].versions


def test_source_and_revised_render_and_disagreement(tmp_path, provider):
    j = job(tmp_path, "studio", 2)
    asyncio.run(listening.Journal(j, tmp_path).run())
    assert j.state == "complete"
    p = j.passages[0]
    assert p.initial[0]["only_first"] == 1 and p.disagreements[0]["only_first"] == 0
    assert p.initial[0]["examples"][0]["pitch"] == 70
    for name, frequency in [("render-0-1.wav", 466.16), ("render-0-2.wav", 440)]:
        sr, x = wavfile.read(provider.sessions[0] / name)
        assert not np.any(x[: int(0.25 * sr)]) and not np.any(x[int(0.76 * sr) :])
        segment = x[round(0.28 * sr) : round(0.66 * sr)]
        peak = np.argmax(abs(np.fft.rfft(segment))) * sr / len(segment)
        assert peak == pytest.approx(frequency, abs=2)
    assert j.passages[0].readers[0].versions[-1].phase == "reconcile"


def test_abstention_and_corrupt_reply_are_safe(client, provider):
    for raw in ("private material not for logs", json.dumps(draft(abstain=True))):
        j = prepare(client)

        async def reply(thread, data):
            return raw

        provider.fail = reply
        state = run(client, j).json()
        assert state["state"] == "paused" and raw not in state["message"]
        assert not state["passages"][0]["readers"][0]["versions"]
        assert client.post(j["id"] + "/open", json={}).status_code == 422
