import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from server import audio
from server.ensemble import EnsembleNote, EnsembleScore, Measure, Track, from_aria
from server.main import app
from server.study import study


def test_polyphony_timing_and_instruments():
    t = Track(id="g", name="Guitar", clef="tab", transpose=-12, strings=[64, 59, 55, 50, 45, 40])
    b = Measure(
        meter="7/8",
        notes=[
            EnsembleNote(start=0, duration=1, track=t.id, pitch=64, string=1, fret=0),
            EnsembleNote(start=0, duration=3.5, track=t.id, pitch=40, string=6, fret=0, voice=2),
            EnsembleNote(start=0, duration=1 / 5, track=t.id, pitch=60, tuplet=5, cents=17),
        ],
    )
    p = EnsembleScore(tracks=[t], bars=[b])
    assert EnsembleScore.model_validate_json(p.model_dump_json()) == p
    for invalid in [dict(tracks=[t, t]), dict(tracks=[]), dict(bars=[b, b]), dict(id="../unsafe")]:
        with pytest.raises(ValidationError):
            EnsembleScore.model_validate({**p.model_dump(), **invalid})
    for changes in [dict(start=-1), dict(duration=4), dict(track="x"), dict(string=4, fret=3)]:
        data = p.model_dump()
        data["bars"][0]["notes"][0].update(changes)
        with pytest.raises(ValidationError):
            EnsembleScore.model_validate(data)


def test_studio_isolation_conflict_exports(tmp_path, monkeypatch):
    monkeypatch.setattr(audio, "DATA", tmp_path)
    base = tmp_path / "study"
    base.mkdir()
    original = study().model_dump_json()
    (base / "project.json").write_text(original)
    (base / "audio.wav").write_bytes(b"test")
    client = TestClient(app)
    url = "/api/ensemble/"
    score = client.post(url + "copy/study").json()
    where = url + "scores/" + score["id"]
    assert score["audio"] and client.get(where).json() == score
    assert client.get(url + "media/" + score["id"] + "/audio.wav").content == b"test"
    assert client.get(url + "media/" + score["id"] + "/score.json").status_code == 404
    score["title"] = "Rehearsal"
    assert client.put(where, json=score).json()["revision"] == 2
    assert client.put(where, json=score).status_code == 409
    assert client.get(where).json()["title"] == "Rehearsal"
    assert (base / "project.json").read_text() == original
    other = client.post(url + "scores", json=score).json()
    assert not other["audio"] and other["id"] != score["id"]
    assert len(client.get(url + "scores").json()) == 2
    for fmt in ("mid", "musicxml", "ly"):
        r = client.post(url + "export/" + fmt, json=score)
        assert r.status_code == 200 and len(r.content) > 100
    assert client.post(url + "scores", json={**score, "id": "../bad"}).status_code == 422


def test_adapter_independent():
    p = study()
    old = p.model_dump_json()
    converted = from_aria(p)
    assert len(converted.bars) == 24 and len(converted.tracks) == 4
    assert p.model_dump_json() == old


def test_every_profile_survives_creation_and_evaluation(tmp_path, monkeypatch):
    monkeypatch.setattr(audio, "DATA", tmp_path)
    client = TestClient(app)
    profiles = client.get("/api/ensemble/profiles").json()
    assert len({x["id"] for x in profiles}) == len(profiles) == 13
    for profile in profiles:
        p = EnsembleScore(profile=profile["id"], tracks=profile["tracks"], bars=[Measure()])
        empty = client.post("/api/ensemble/assess", json=dict(score=p.model_dump())).json()
        assert empty["accuracy"] is None and empty["agreement"] is None
        p.bars[0].notes.append(EnsembleNote(track=p.tracks[0].id, pitch=65, start=0, duration=0.5))
        res = client.post(
            "/api/ensemble/assess", json=dict(score=p.model_dump(), reference=p.model_dump())
        ).json()
        assert res["accuracy"] == 100 and res["comparison"]["matched"] == 1
        assert all(
            {"source", "reason", "fix", "track", "id", "bar", "note", "category"} <= set(f)
            for f in res["findings"]
        )
