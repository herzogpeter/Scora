"""Local comparison of independent recordings. No signed-in provider or external data."""

from itertools import combinations

import numpy as np
import pytest
from fastapi.testclient import TestClient

from server import astra, audio, codex, listening, studio, transcription
from server.ensemble import EnsembleNote, EnsembleScore, Measure, Track
from server.main import app


def note(name, pitch, start, **flags):
    return EnsembleNote(id=name, track="one", pitch=pitch, start=start, duration=1, **flags)


def heard(pitch, seconds, **changes):
    data = dict(
        staff=0,
        pitch=pitch,
        voice=1,
        cents=0,
        velocity=89,
        start=seconds,
        end=seconds + 0.5,
        carry=False,
        continues=False,
        uncertain=False,
    )
    return astra.Tone(**(data | changes))


@pytest.fixture
def saved(monkeypatch, tmp_path):
    monkeypatch.setattr(audio, "DATA", tmp_path)
    monkeypatch.setattr(codex, "connection", lambda: pytest.fail("No remote call"))
    bars = [Measure(start=2 * i, end=2 * i + 2) for i in range(14)]
    bars[0].notes = [note("before", 68, 3, tie=True)]
    bars[1].notes = [
        note("tied", 68, 0),
        note("pin", 70, 1, locked=True),
        note("fix", 72, 2),
        note("move", 75, 3),
    ]
    bars[2].notes = [note("unchanged", 65, 0), note("omitted", 76, 1)]
    bars[3].notes = [note("after", 80, 0)]
    score = EnsembleScore(
        tracks=[Track(id="one", name="Flute"), Track(id="two", name="Oboe")],
        bars=bars,
        audio=True,
        revision=4,
    )
    path = studio.root() / score.id
    path.mkdir(parents=True)
    studio.persist(path, score)
    audio.save_wav(path / "audio.wav", np.zeros(28 * audio.SR, dtype="float32"))
    body = dict(project=score.id, revision=score.revision)
    client = TestClient(app, base_url="http://127.0.0.1/api/ensemble/transcriptions/")
    return client, score, body


def prepare(client, source, count=2):
    opts = dict(mode="quick", minutes=1, listeners=1)
    return client.post("passage", json=dict(**source, index=1, count=count, options=opts))


def store(client, source, notes, **changes):
    j = transcription.stored(prepare(client, source).json()["id"])
    fields = dict(
        heard=True,
        abstain=False,
        summary="Fixture",
        meter="4/4",
        bpm=120,
        key="C major",
        tuning=440,
        first=0,
        notes=notes,
    )
    draft = astra.Draft(**(fields | changes))
    j.state = "complete"
    j.passages[0].readers[0].versions.append(listening.Version(phase="draft", draft=draft))
    j.save(transcription.directory(j.id))
    return j


def test_local_edits_match_exact_version_and_stay_independent(saved):
    client, score, source = saved
    j = store(
        client,
        source,
        [
            heard(69, 0),
            heard(71, 0.5),
            heard(73, 1),
            heard(75, 1.5, staff=1),
            heard(65, 2),
            heard(65, 3),
            heard(70, 3.5, uncertain=True),
        ],
    )
    reader = j.passages[0].readers[0]
    revision = reader.versions[0].model_copy(deep=True)
    revision.draft.notes = []
    reader.versions.append(revision)
    j.save(transcription.directory(j.id))
    originals = {p: p.read_bytes() for p in audio.DATA.rglob("*.json")}
    url = j.id + "/proposals"
    assert client.post(url, json=dict(**source, choice={})).json()["groups"] == []
    r = client.post(url, json=dict(**source, choice=dict(passage=0, reader=0, version=0)))
    assert r.status_code == 200, r.text
    result = r.json()
    assert (result["index"], result["count"]) == (1, 2)
    groups = result["groups"]
    assert [g["remove"] for g in groups] == [["fix"], ["move"], []]
    assert [(x["bar"], x["note"]["track"], x["note"]["pitch"]) for g in groups for x in g["add"]] == [
        (1, "one", 73),
        (1, "two", 75),
        (2, "one", 65),
    ]
    for size in range(4):
        for subset in combinations(groups, size):
            p = score.model_dump()
            for group in subset:
                for b in p["bars"]:
                    b["notes"] = [n for n in b["notes"] if n["id"] not in group["remove"]]
                for entry in group["add"]:
                    assert entry["note"]["locked"]
                    p["bars"][entry["bar"]]["notes"].append(entry["note"])
            applied = EnsembleScore.model_validate(p)
            assert applied.bars[0] == score.bars[0] and applied.bars[3:] == score.bars[3:]
    assert {p: p.read_bytes() for p in audio.DATA.rglob("*.json")} == originals


def test_reject_mismatch_stale_job_or_score(saved):
    client, score, source = saved
    j = store(client, source, [heard(69, 1)])
    url = j.id + "/proposals"

    def status(**kw):
        return client.post(url, json=dict(source, choice={}) | kw).status_code

    assert status(project="0" * 32) == status(revision=8) == 409
    assert status(choice={"reader": 2}) == 422
    j.state = "running"
    j.save(transcription.directory(j.id))
    assert status() == 409 and transcription.stored(j.id).state == "running"
    j.state = "complete"
    j.save(transcription.directory(j.id))
    score.revision += 1
    studio.persist(studio.directory(score.id), score)
    assert status() == 409
    assert client.post(j.id + "/preview", json={}).status_code == 200


@pytest.mark.parametrize("change", [{"meter": "2/4"}, {"tuning": 415}, {"key": "C minor"}, {"bpm": 60}])
def test_different_grid_is_comparison_only(saved, change):
    client, _, source = saved
    j = store(client, source, [heard(69, 1)], **change)
    r = client.post(j.id + "/proposals", json=dict(**source, choice={}))
    assert r.status_code == 422 and "Comparison only" in r.json()["detail"]


def test_revisit_bounded_to_one_window(saved):
    client, score, source = saved
    for i, b in enumerate(score.bars):
        b.start = i * 3
        b.end = i * 3 + 3
    folder = studio.directory(score.id)
    studio.persist(folder, score)
    r = prepare(client, source, 8)
    assert r.status_code == 200, r.text
    assert len(r.json()["passages"]) == 1 and r.json()["passages"][0]["end"] == 24
    assert prepare(client, source, 9).status_code == 422
    score.bars[8].end = score.bars[9].start = 27.25
    studio.persist(folder, score)
    assert prepare(client, source, 8).status_code == 422


def test_retiming_respects_dynamics_and_protected_silence(saved):
    client, score, source = saved
    score.bars[1].notes[2].velocity = 42
    score.bars[2].protected = True
    studio.persist(studio.directory(score.id), score)
    j = store(client, source, [heard(72, 1.125, end=1.5), heard(64, 2), heard(70, 3)])
    result = client.post(j.id + "/proposals", json=dict(**source, choice={})).json()
    (group,) = result["groups"]
    assert group["remove"] == ["fix"]
    new = group["add"][0]["note"]
    assert (new["start"], new["duration"], new["velocity"]) == (2.25, 0.75, 42)


def test_ties_unresolved_splits_and_different_clocks_require_manual_review(saved):
    client, score, source = saved
    j = store(
        client,
        source,
        [
            heard(72, 1, end=1.25),
            heard(72, 1.25, end=1.5),
            heard(74, 1.5, end=2.5),
        ],
    )
    url = j.id + "/proposals"
    assert client.post(url, json=dict(**source, choice={})).json()["groups"] == []
    for mutate in ("tracks", "pulses", "boundary"):
        changed = score.model_copy(deep=True)
        if mutate == "tracks":
            changed.tracks.reverse()
        elif mutate == "pulses":
            changed.bars[1].pulses = [0.24, 0.5, 0.75]
        else:
            changed.bars[1].end = changed.bars[2].start = 4.01
        studio.persist(studio.directory(score.id), changed)
        assert client.post(url, json=dict(**source, choice={})).status_code == 422
