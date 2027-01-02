"""Exercise the local API in-process. All files are unique temporary originals."""

import json
import wave
from io import BytesIO

import numpy as np
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from server import audio, recordings, studio
from server.ensemble import EnsembleNote, EnsembleScore, Measure, Track


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(audio, "DATA", tmp_path / "data")
    app = FastAPI()
    app.include_router(studio.router)
    app.include_router(recordings.router)
    return TestClient(app, base_url="http://127.0.0.1/api/ensemble/")


def draft():
    return EnsembleScore(
        tracks=[Track(id="v", name="Reed")],
        bars=[
            Measure(
                notes=[
                    EnsembleNote(id="tone", track="v", pitch=69, start=1, duration=2, confidence=0.5)
                ]
            )
        ],
    )


def test_compare_preview_save_correct_export_rollback(client, tmp_path):
    original = draft()
    t = np.arange(2 * audio.SR) / audio.SR
    audio.save_wav(tmp_path / "audio.wav", 0.4 * np.sin(880 * np.pi * t))
    (tmp_path / "detections.json").write_text(json.dumps({"original": original.model_dump()}))
    saved = studio.create(original, tmp_path)
    pid = saved.id
    url = "scores/" + pid
    score = client.get(url).json()
    assert score == client.get(f"draft/{pid}/first").json()
    assert client.get(f"draft/{pid}/previous").status_code == 404
    # The clip is in recording seconds and obeys both bounds.
    clip = client.get(f"excerpt/{pid}?start=0.5&end=1.5")
    assert clip.status_code == 200
    with wave.open(BytesIO(clip.content)) as source:
        assert source.getnframes() == audio.SR
        assert source.getframerate() == audio.SR
    for a, b in [(1, 1), (-1, 1), (0, 13), (3, 4), ("nan", "inf")]:
        assert client.get(f"excerpt/{pid}?start={a}&end={b}").status_code == 422
    args = dict(score=score, meter="4/4", rate="double")
    preview = client.post("reading", json=args).json()
    assert preview["attacks"] == 1 and preview["splits"] == 1
    alternative = preview["score"]
    assert client.post("plan", json=alternative).json() == client.post("plan", json=score).json()
    assert client.get(url).json() == score
    assert client.post("reading", json=dict(args, pickup=5)).status_code == 422
    stored = client.put(url, json=alternative).json()
    assert client.put(url, json=score).status_code == 409
    assert client.get(url).json() == stored
    stored["bars"][0]["notes"][0]["velocity"] = 49
    corrected = client.put(url, json=stored).json()
    for fmt in ("musicxml", "mid", "ly"):
        response = client.post("export/" + fmt, json=corrected)
        assert response.status_code == 200 and response.content
    previous = client.get(f"draft/{pid}/previous").json()
    assert previous["bars"] == alternative["bars"]
    first = client.get(f"draft/{pid}/first").json()
    assert first == dict(score, revision=3)
    assert client.get(url).json() == corrected
    assert client.put(url, json=first).json() == dict(score, revision=4)
    assert client.get(f"draft/{pid}/previous").json()["bars"] == corrected["bars"]
    assert client.get(f"media/{pid}/previous.json").status_code == 404
    assert client.get(f"media/{pid}/detections.json").status_code == 404


def test_first_save_for_json_is_preserved(client):
    score = client.post("scores", json=draft().model_dump()).json()
    pid = score["id"]
    for i in (1, 2, 3):
        res = client.put("scores/" + pid, json=dict(score, title=str(i), revision=i))
        assert res.status_code == 200
    assert client.get(f"draft/{pid}/first").json() == dict(score, revision=4)
    assert client.get(f"draft/{pid}/previous").json()["title"] == "2"


def test_one_window_local_decoder_to_saved_draft(client, tmp_path, monkeypatch):
    """Use the shipped recognizer, one CPU thread and a generated tone under one second."""
    from importlib.util import find_spec
    from pathlib import Path
    from types import SimpleNamespace

    import onnxruntime as ort
    from scipy.io import wavfile

    package = find_spec("basic_pitch")
    if not package or not (Path(package.origin).parent / "saved_models/icassp_2022/nmp.onnx").exists():
        pytest.skip("Local Basic Pitch model absent")
    session = ort.InferenceSession

    def serial(path, options, **kwargs):
        options.intra_op_num_threads = options.inter_op_num_threads = 1
        return session(path, options, **kwargs)

    monkeypatch.setattr(ort, "InferenceSession", serial)
    monkeypatch.setattr(audio, "onnx", audio.onnx.__wrapped__)
    t = np.arange(int(0.95 * audio.SR)) / audio.SR
    envelope = np.clip(np.minimum(t - 0.11, 0.77 - t) * 50, 0, 1)
    y = (0.3 * np.sin(2 * np.pi * 440 * t) * envelope).astype("float32")
    # Run the real import handler synchronously without a background worker,
    # service, application lifespan, or pre-existing project directory.
    monkeypatch.setattr(recordings, "worker", SimpleNamespace(submit=lambda fn, *args: fn(*args)))
    monkeypatch.setattr(recordings, "jobs", {})
    stream = BytesIO()
    wavfile.write(stream, audio.SR, (y * 32767).astype("int16"))
    upload = client.post(
        "import",
        files={"file": ("original.wav", stream.getvalue(), "audio/wav")},
        data={"profile": "solo", "bpm": 120, "align": False, "title": "Test tone"},
    )
    assert upload.status_code == 200
    task = client.get("jobs/" + upload.json()["id"]).json()
    assert "score" in task, task
    saved = task["score"]
    pid = saved["id"]
    assert saved["captured"] and saved["audio"]
    assert client.get(f"media/{pid}/source.flac").content[:4] == b"fLaC"
    assert client.get(f"media/{pid}/spectrum.png").content[:4] == b"\x89PNG"
    events = client.post("plan", json=saved).json()["events"]
    assert any(e["pitch"] == 69 and e["start"] < 0.3 and e["end"] > 0.5 for e in events)
    assert client.get(f"draft/{pid}/first").json() == saved
    assert client.post("export/musicxml", json=saved).content.startswith(b"<?xml")
    passage = dict(score=saved, index=0, count=1)
    raw = client.post("raw-draft", json=passage).json()
    assert any(e["pitch"] == 69 for e in raw["render"]["events"])
    assert client.post("listen-again", json=passage).status_code == 200
    assert client.post("evidence", json=passage).status_code == 200
    preview = client.post("reading", json=dict(score=saved, rate="double", meter="4/4")).json()
    assert client.post("plan", json=preview["score"]).json()["events"] == events
    assert client.get("scores/" + pid).json() == saved


def review_tone(tmp_path, pitch=69, start=0.5, end=1.5):
    t = np.arange(2 * audio.SR) / audio.SR
    hz = 440 * 2 ** ((pitch - 69) / 12)
    audio.save_wav(tmp_path / "audio.wav", 0.32 * np.sin(hz * 2 * np.pi * t) * (t >= start) * (t < end))
    return studio.create(draft(), tmp_path).model_dump()


def check(client, score, **kwargs):
    return client.post("listen-again", json={"score": score, "index": 0, "count": 1, **kwargs})


def test_render_source_and_propose_one_semitone(client, tmp_path):
    p = review_tone(tmp_path, pitch=70)
    response = check(client, p)
    assert response.status_code == 200
    (row,) = response.json()
    assert (row["id"], row["pitch"], row["duration"]) == ("tone", 70, 2)
    assert client.get("scores/" + p["id"]).json() == p
    assert client.post("plan", json=p).json()["events"][0]["pitch"] == 69
    p["bars"][0]["notes"][0].update(pitch=70, locked=True, confidence=None)
    assert client.post("plan", json=p).json()["events"][0]["pitch"] == 70
    assert check(client, p).json() == []
    edited = client.put("scores/" + p["id"], json=p).json()
    assert client.get("draft/" + p["id"] + "/first").json()["bars"][0]["notes"][0]["pitch"] == 69
    assert edited["bars"] == p["bars"]


@pytest.mark.parametrize("end, duration", [(1.375, 1.75), (1.625, 2.25), (1.25, 1.5)])
def test_nearby_release_change(client, tmp_path, end, duration):
    p = review_tone(tmp_path, end=end)
    (row,) = check(client, p).json()
    assert row["duration"] == duration and row["pitch"] == 69


def test_local_abstentions_protected_symbols_and_bounds(client, tmp_path):
    p = review_tone(tmp_path, pitch=70)
    b = p["bars"][0]
    n = b["notes"][0]
    for protection in [
        dict(locked=True),
        dict(lyric="word"),
        dict(technique="legato"),
        dict(tuplet=3),
        dict(cents=5),
        dict(tie=True),
        dict(offset=0.1),
    ]:
        b["notes"] = [dict(n, **protection)]
        assert check(client, p).json() == []
    for pitch in [69, 70]:
        b["notes"] = [n, dict(n, id="other", pitch=pitch)]
        assert check(client, p).json() == []
    b["notes"] = [dict(n, id="lead", start=0, duration=1, tie=True), n]
    assert check(client, p).json() == []
    b["notes"] = [n]
    assert check(client, p, count=2).status_code == 422
    assert check(client, p, count=3).status_code == 422
    assert check(client, p, index=-1).status_code == 422
    b["end"] = 12.01
    assert check(client, p).status_code == 422
    b["end"] = 2
    b["notes"] = [dict(n, id="t" + str(i)) for i in range(129)]
    assert check(client, p).status_code == 422
    for pitch in [69, 72]:
        assert check(client, review_tone(tmp_path, pitch=pitch)).json() == []
    assert check(client, review_tone(tmp_path, end=0.5)).json() == []


def test_second_draft_compares_counts_pitches_and_absolute_clock(client, tmp_path):
    p = review_tone(tmp_path)
    other = json.loads(json.dumps(p))

    def compare():
        return client.post("second-draft", json=dict(score=p, index=0, count=1, other=other))

    n = other["bars"][0]["notes"][0]
    n["id"] = "new"
    assert compare().json()["current"] == compare().json()["other"] == []
    other["bars"][0]["notes"].append(dict(n, id="copy"))
    r = compare().json()
    assert r["current"] == [] and r["other"] == [["v", 69, 0, 0.5, 1.5]]
    assert len(r["render"]["events"]) == 2
    other["bars"][0]["notes"] = [n]
    other["bars"][0]["end"] = 4
    r = compare().json()
    assert r["current"][0][-2:] == [0.5, 1.5] and r["other"][0][-2:] == [1, 3]
    assert r["targets"] == [{"bar": 0, "id": "tone"}]
    other["bars"][0]["start"] = 0.001
    assert compare().status_code == 422
    other["bars"][0]["start"] = 0
    other["tuning"] = 442
    assert compare().status_code == 422
    other["tuning"] = 440
    other["tracks"][0]["id"] = n["track"] = "wrong"
    assert compare().status_code == 422
    assert client.get("scores/" + p["id"]).json() == p
    assert len(client.get("scores").json()) == 1


def test_comparison_targets_first_tied_attack_and_abstains_on_ambiguous_unison(client):
    p = draft()
    p.audio = True
    head = p.bars[0].notes[0]
    head.duration, head.tie = 3, True
    tail = head.model_copy(update=dict(start=0, duration=1, id="tail", tie=False))
    p.bars.append(Measure(start=2, end=4, notes=[tail]))
    other = p.model_copy(deep=True)

    def compare():
        r = client.post(
            "second-draft",
            json=dict(score=p.model_dump(), other=other.model_dump(), index=1, count=1),
        )
        assert r.status_code == 200, r.text
        return r.json()

    assert compare()["targets"] == []
    p.bars[0].notes.append(head.model_copy(update=dict(id="second", voice=2)))
    p.bars[1].notes.append(tail.model_copy(update=dict(id="second-tail", voice=2)))
    r = compare()
    assert r["current"] == [["v", 69, 0, 0.5, 2.5]]
    assert r["targets"] == [{"bar": 0, "id": None}]
    other.bars[0].notes.clear()
    other.bars[1].notes.clear()
    assert compare()["targets"] == [{"bar": 0, "id": "tone"}, {"bar": 0, "id": "second"}]


def test_disconnected_review_breaks_before_next_note(client, tmp_path, monkeypatch):
    import asyncio

    from server import passage_review

    class Gone:
        async def is_disconnected(self):
            return True

    def interrupted(*args):
        yield None
        pytest.fail("continued after cancellation")

    monkeypatch.setattr(passage_review, "proposals", interrupted)
    p = review_tone(tmp_path)
    req = passage_review.Passage(score=p, index=0, count=1)
    response = asyncio.run(studio.listen_again(req, Gone()))
    assert response.status_code == 499
    assert client.get("scores/" + p["id"]).json() == p


def test_raw_unquantized_preview_not_rewritten_or_deduplicated(client, tmp_path):
    p = draft()
    event = dict(track="v", pitch=69, start=0.437, end=1.488, confidence=0.5, voice=1)
    audio.save_wav(tmp_path / "audio.wav", np.zeros(audio.SR * 2, dtype="float32"))
    snapshot = json.dumps(
        dict(original=p.model_dump(), hits=[event, event, dict(event, start=2, end=3)])
    )
    (tmp_path / "detections.json").write_text(snapshot)
    saved = studio.create(p, tmp_path)
    q = saved.model_dump()

    def compare():
        return client.post("raw-draft", json=dict(score=q, index=0, count=1))

    answer = compare().json()
    assert answer["current"] == [["v", 69, 0, 0.5, 1.5]]
    assert answer["targets"] == [{"bar": 0, "id": "tone"}]
    assert answer["other"] == [["v", 69, 0, 0.437, 1.488]] * 2
    assert len(answer["render"]["events"]) == 2
    assert studio.load(saved.id) == saved
    assert (studio.directory(saved.id) / "detections.json").read_text() == snapshot
    q["tuning"] = 441
    assert compare().status_code == 422


def test_passage_plan_resolves_ties_pedal_and_exact_edges_before_filtering(client):
    def n(name, pitch, start, duration, **kw):
        return EnsembleNote(id=name, track="p", pitch=pitch, start=start, duration=duration, **kw)

    piece = EnsembleScore(
        tracks=[Track(id="p", name="Piano", family="piano")],
        bars=[
            Measure(
                notes=[
                    n("before", 60, 0, 1),
                    n("held", 61, 2, 1),
                    n("pedal", 64, 2, 2, technique="pedal"),
                    n("start", 65, 3, 1, tie=True),
                ]
            ),
            Measure(
                start=2,
                end=4,
                notes=[
                    n("pedal2", 64, 0, 1, technique="pedal"),
                    n("end", 65, 0, 2),
                    n("at-end", 66, 2, 1),
                ],
            ),
        ],
    ).model_dump()
    whole = client.post("plan", json=piece).json()["events"]
    window = client.post("plan?start=2&end=3", json=piece).json()
    assert window["events"] == [event for event in whole if event["end"] > 2 and event["start"] < 3]
    assert window["duration"] == 1
    assert [(e["pitch"], e["start"], e["end"]) for e in window["events"]] == [
        (61, 1, 2.5),
        (64, 1, 2.5),
        (65, 1.5, 3),
        (64, 2, 2.5),
    ]
    assert not client.post("plan?start=3.5&end=4", json=piece).json()["events"]
    for query in ["start=0", "end=1", "start=3&end=3", "start=0&end=13", "start=nan&end=4"]:
        assert client.post("plan?" + query, json=piece).status_code == 422
