import json

import numpy as np
import pytest
from fastapi.testclient import TestClient
from scipy.io import wavfile

from server import audio, main
from server.editions import differences
from server.exports import musicxml
from server.music import Project
from server.study import study


def test_draft_overlap():
    p = study()
    assert all(x["agreement"] == 1 for x in differences(p, p))
    ref = p.model_copy(deep=True)
    ref.bars[9].parts[0][0].p = "R"
    d = differences(p, ref)
    assert d[0]["bar"] == 10 and 0 < d[0]["agreement"] < 1


def test_reference_roundtrip_and_copy(tmp_path, monkeypatch):
    monkeypatch.setattr(audio, "DATA", tmp_path)
    monkeypatch.setattr(main, "DATA", tmp_path)
    client = TestClient(main.app)
    p = study()
    folder = tmp_path / p.id
    folder.mkdir()
    original = p.model_dump_json()
    (folder / "project.json").write_text(original)
    (folder / "spectrum.png").write_bytes(b"test")
    (folder / "peaks.json").write_text("[]")
    wavfile.write(
        folder / "audio.wav", audio.SR, np.zeros(round(audio.SR * p.duration), dtype=np.int16)
    )
    xml = musicxml(p)
    files = {"file": ("edition.musicxml", xml, "application/xml")}
    info = client.post("/api/reference/inspect", files=files)
    assert info.status_code == 200, info.text
    assert len(info.json()["mapping"]) == 4
    payload = {"bpm": p.bpm, "tuning": p.tuning, "mapping": info.json()["mapping"]}
    imp = client.post("/api/reference/read", data={"options": json.dumps(payload)}, files=files)
    assert imp.status_code == 200, imp.text
    body = {"project": p.model_dump(mode="json"), "reference": imp.json()}
    assert client.post("/api/accuracy", json=body).json()["exact"]["f1"] == 1
    aligned = client.post("/api/reference/align", json={**body, "anchors": {"4": 10.1}})
    assert aligned.status_code == 200, aligned.text
    body["reference"] = aligned.json()["project"]
    assert body["reference"]["starts"][3] == pytest.approx(10.1)
    res = client.post("/api/reference/copy", json=body)
    assert res.status_code == 200, res.text
    pid = res.json()["id"]
    assert pid != p.id and (folder / "project.json").read_text() == original
    new = Project.model_validate_json((tmp_path / pid / "project.json").read_text())
    assert new.edition and new.bars[0].figures_edited and new.bars[0].source_measure == 1
    assert client.get("/api/project/" + pid).status_code == 200
    body["reference"]["starts"][-1] = 500
    assert client.post("/api/reference/copy", json=body).status_code == 422
