import io
import time

import numpy as np
from fastapi.testclient import TestClient
from scipy.io import wavfile

from analysis.accuracy.genre_cases import PROBES, fixture
from server import audio
from server.ensemble import Measure
from server.main import app
from server.performance import Hit
from server.recognition import write_events


def test_measures_keep_overlaps_and_split_without_reattack():
    bars = [Measure(start=i * 2, end=(i + 1) * 2) for i in range(2)]
    write_events(
        bars,
        [Hit(1.5, 3.0, 64, "rh", 0.91), Hit(1.5, 2.0, 72, "rh", 0.8), Hit(1.51, 2.2, 64, "rh", 0.69)],
        4,
    )
    assert [(n.pitch, n.tie, n.duration) for b in bars for n in b.notes] == [
        (64, True, 1),
        (72, False, 1),
        (64, False, 2),
    ]


def test_real_import_creates_isolated_recording_and_evidence(tmp_path, monkeypatch):
    monkeypatch.setattr(audio, "DATA", tmp_path)
    c = TestClient(app)
    buf = io.BytesIO()
    y, _ = fixture(PROBES["piano"])
    wavfile.write(buf, audio.SR, np.rint(32768 * y).astype("int16"))
    files = {"file": ("probe.wav", buf.getvalue(), "audio/wav")}
    url = "/api/ensemble/"
    assert c.post(url + "import", data={"profile": "unknown"}, files=files).status_code == 422
    answer = c.post(
        url + "import", data={"profile": "piano", "bpm": 120, "title": "Diagnostic"}, files=files
    )
    job = answer.json()["id"]
    for _ in range(200):
        data = c.get(url + "jobs/" + job).json()
        if "score" in data or "error" in data:
            break
        time.sleep(0.05)
    assert "score" in data, data
    score = data["score"]
    assert len(score["bars"]) == 6 and score["audio"] and score["revision"] == 1
    assert {n["track"] for b in score["bars"] for n in b["notes"]} == {"lh", "rh"}
    assert c.get(url + "media/" + score["id"] + "/spectrum.png").content.startswith(b"\x89PNG")
    assert c.post(url + "assess", json={"score": score}).json()["agreement"] is not None
    assert not list(tmp_path.rglob("upload"))


def test_confirmed_pedal_only_on_both_hands():
    import mido

    from server.ensemble import EnsembleNote, EnsembleScore
    from server.ensemble_export import midi_bytes
    from server.profiles import tracks

    note = EnsembleNote(track="rh", pitch=72, start=0, duration=2, technique="possible pedal")
    score = EnsembleScore(tracks=tracks("piano"), bars=[Measure(notes=[note])])

    def events():
        midi = mido.MidiFile(file=io.BytesIO(midi_bytes(score)))
        return [
            [m.value for m in line if m.type == "control_change" and m.control == 64]
            for line in midi.tracks[1:]
        ]

    assert events() == [[], []]
    note.technique = "pedal"
    assert events() == [[127, 0], [127, 0]]


def test_invalid_instrumentation_cannot_queue_work():
    c = TestClient(app)
    for data in [
        {"profile": "orchestra", "parts": parts}
        for parts in ("null", "[]", "{}", '["fl","fl"]', '["unknown"]', '[["vc"]]', "{")
    ] + [{"profile": "solo", "parts": '["fl"]'}]:
        result = c.post("/api/ensemble/import", data=data, files={"file": ("probe.wav", b"unused")})
        assert result.status_code == 422 and "instrumentation" in result.json()["detail"]


def test_orchestra_import_writes_only_requested_instruments(tmp_path, monkeypatch):
    monkeypatch.setattr(audio, "DATA", tmp_path)
    c = TestClient(app)
    buf = io.BytesIO()
    y, _ = fixture(PROBES["solo"])
    wavfile.write(buf, audio.SR, np.rint(32768 * y).astype("int16"))
    url = "/api/ensemble/"
    response = c.post(
        url + "import",
        data={"profile": "orchestra", "parts": '["vc","fl","cl"]', "bpm": 120},
        files={"file": ("solo.wav", buf.getvalue(), "audio/wav")},
    )
    job = response.json()["id"]
    for _ in range(200):
        data = c.get(url + "jobs/" + job).json()
        if "score" in data or "error" in data:
            break
        time.sleep(0.05)
    assert "score" in data, data
    p = data["score"]
    assert [t["id"] for t in p["tracks"]] == ["fl", "cl", "vc"]
    notes = [n for b in p["bars"] for n in b["notes"]]
    assert notes and all(n["track"] in {"fl", "cl", "vc"} for n in notes)
    assert all(0 <= n["confidence"] <= 1 for n in notes)
    for ext in ("ly", "mid", "musicxml"):
        r = c.post(url + "export/" + ext, json=p)
        assert r.status_code == 200 and r.content


def test_individual_tracks_preserve_unison_and_reject_bad_timing(tmp_path, monkeypatch):
    monkeypatch.setattr(audio, "DATA", tmp_path)
    client = TestClient(app)
    y, _ = fixture(PROBES["solo"])
    url = "/api/ensemble/"
    opts = {"profile": "orchestra", "parts": '["vn2","vn1"]', "bpm": 120}

    def wav(data):
        f = io.BytesIO()
        wavfile.write(f, audio.SR, (32767 * data).astype("int16"))
        return ("source.wav", f.getvalue(), "audio/wav")

    main = ("file", wav(y))
    stem = ("isolated", wav(y))
    assert client.post(url + "import", data=opts, files=[main, stem]).status_code == 422

    def analyze(last):
        reply = client.post(url + "import", data=opts, files=[main, stem, last])
        assert reply.status_code == 200
        for _ in range(200):
            value = client.get(url + "jobs/" + reply.json()["id"]).json()
            if "score" in value or "error" in value:
                return value
            time.sleep(0.05)
        raise AssertionError("Analysis timed out")

    assert "within 80 ms" in analyze(("isolated", wav(y[: -audio.SR])))["error"]
    assert client.get(url + "scores").json() == []
    result = analyze(stem)
    assert "score" in result, result
    score = result["score"]
    streams = client.get(url + "sources/" + score["id"]).json()
    assert streams == ["audio.wav", "source.flac", "part-vn1.wav", "part-vn2.wav"]
    parts = [
        [
            (i, n["pitch"], n["start"], n["duration"])
            for i, b in enumerate(score["bars"])
            for n in b["notes"]
            if n["track"] == part
        ]
        for part in ("vn1", "vn2")
    ]
    assert parts[0] and parts[0] == parts[1]
    assert client.get(url + "media/" + score["id"] + "/part-vn1.wav").content[:4] == b"RIFF"
    assert client.get(url + "media/" + score["id"] + "/detections.json").status_code == 404
    assert client.get(url + "media/" + score["id"] + "/score.json").status_code == 404
