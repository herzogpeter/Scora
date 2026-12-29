from io import BytesIO
from xml.etree.ElementTree import fromstring

import mido
import numpy as np
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from server import main
from server.audio import predict, quantize, separate_parts
from server.exports import export_midi, lilypond, musicxml
from server.music import Bar, Note, Project, infer_figure, realize, spell, suggested
from server.rules import evaluate
from server.study import study


def phrase(upper, bass, figures=None, key="C major"):
    def part(seq):
        pitches = seq.split()
        return [Note(p=x, d=16 // len(pitches)) for x in pitches]

    bar = Bar(parts=[part(upper), part("R"), part("R"), part(bass)], figures=figures or {})
    return Project(
        id="study",
        title="Rule test",
        bars=[bar],
        bpm=60,
        key=key,
        meter="4/4",
        tuning=440,
        duration=4,
        starts=[0, 4],
    )


def checks(project):
    return {f["rule"] for f in evaluate(project)["flags"]}


@pytest.mark.parametrize(
    "bass,upper,key,fig",
    [
        ("D3", ["F4", "A4"], "D minor", "5/3"),
        ("B2", ["D4", "F4", "G4"], "C major", "6/5"),
        ("G2", ["F4", "D4", "B3"], "C major", "7"),
        ("A2", ["G4", "E4", "C#4"], "D minor", "7/#3"),
        ("E3", ["G4", "C5"], "C major", "6"),
        ("D3", ["B4", "G4", "F4"], "C major", "4/3"),
        ("C3", ["B4"], "F major", "n7"),
        ("G2", ["C4", "E4"], "C major", "6/4"),
        ("D3", ["R", "D4"], "D minor", ""),
        ("R", ["A4"], "G major", ""),
    ],
)
def test_interval_spelling(bass, upper, key, fig):
    assert infer_figure(bass, upper, key) == fig


def test_figures_and_resolution():
    assert suggested(phrase("F4 E4", "C3").bars[0], "C major") == {0: "4", 8: "3"}
    assert suggested(phrase("D4 C4", "C3").bars[0], "C major") == {0: "9", 8: "8"}
    assert "figures" not in checks(phrase("C#5", "A2", {0: "#"}, "D minor"))
    assert "figures" in checks(phrase("C5", "A2", {0: "#"}, "D minor"))
    assert "figures" not in checks(phrase("F#4", "D3", {0: "#3"}, "G major"))
    assert "figures" not in checks(phrase("F4", "D3", {0: "n3"}, "G major"))
    assert "figures" in checks(phrase("F4", "D3", {0: "3"}, "G major"))
    assert "seventh" in checks(phrase("F4 B4", "G2", {0: "7"}))
    assert "seventh" not in checks(phrase("F4 E4", "G2 C3", {0: "7"}))
    assert spell(73, "D minor") == "C#5"
    assert set(realize("A2", "7/#3", "D minor")) == {61, 64, 55}
    assert set(realize("E3", "6", "C major")) == {55, 60}


def test_parallel_and_contrary_motion():
    assert "parallel" in checks(phrase("G4 A4", "C3 D3"))
    assert "parallel" in checks(phrase("C4 D4", "C3 D3"))
    assert "parallel" not in checks(phrase("G4 F4", "C3 D3"))
    assert "parallel" not in checks(phrase("G4 F4", "C3 B2"))
    assert "parallel" not in checks(phrase("G4 A4", "C3 R"))


def test_dissonance_preparation_and_cadence():
    assert "dissonance" in checks(phrase("F4 A4", "C3"))
    assert "dissonance" not in checks(phrase("F4 F4 F4 E4", "D3 C3"))
    assert "leading" in checks(phrase("D5 E5", "B2 C3"))
    assert "leading" not in checks(phrase("G4 E5", "B2 C3"))
    assert "cadence" in checks(phrase("Bb4 C5", "G2 C3"))
    assert "cadence" not in checks(phrase("B4 C5", "G2 C3"))
    assert evaluate(phrase("E4", "C3"))["metrics"]["Cadence"] is None
    assert evaluate(phrase("R", "R"))["score"] is None


def test_critique_has_provenance_and_updates():
    p = study()
    report = evaluate(p)
    for f in report["flags"]:
        rule = report["rules"][f["rule"]]
        assert all(rule[k] for k in ("author", "url", "procedure", "locator", "work"))
    assert {x["author"] for x in report["rules"].values()} == {"Gasparini", "Fux", "Heinichen"}
    p.bars[8].figures = suggested(p.bars[8], p.key)
    assert evaluate(p)["score"] > report["score"]


def test_duration_and_notation_validation():
    p = study().model_dump()
    p["bars"][0]["parts"][0][0]["d"] = 4
    with pytest.raises(ValidationError):
        Project.model_validate(p)
    p = study().model_dump()
    p["bars"][0]["figures"] = {16: "7"}
    with pytest.raises(ValidationError):
        Project.model_validate(p)


def test_export_alignment():
    p = phrase("F4 E4", "C3", {0: "4", 8: "3"})
    root = fromstring(musicxml(p))
    assert len(root.findall("part")) == 4
    bass = root.findall("part")[-1].find("measure")
    assert [n.tag for n in bass][-3:] == ["figured-bass", "figured-bass", "note"]
    assert [n.text for n in bass.findall("figured-bass/duration")] == ["8", "8"]
    assert b"<4>16*8 <3>16*8" in lilypond(p)
    file = mido.MidiFile(file=BytesIO(export_midi(p)))
    assert len(file.tracks) == 6
    assert abs(file.length - 4) < 0.001
    p = study()
    p.starts[1] += 0.32
    file = mido.MidiFile(file=BytesIO(export_midi(p)))
    assert len([m for m in file.tracks[0] if m.type == "set_tempo"]) == 3
    assert abs(file.length - p.duration) < 0.001


def test_basic_pitch_inference():
    sr = 22050
    t = np.arange(sr * 2) / sr
    y = (0.5 * np.sin(2 * np.pi * 440 * t) * np.minimum(1, t * 20)).astype("float32")
    notes = predict(y, 440, lambda *args: None, 0, 1)
    bars = quantize(notes, None, 1, 16, 0.125, 2, "C major")
    assert sum(n.d for n in bars[0].parts[0] if n.p == "A4") >= 10


def test_voice_bleed_is_excluded():
    probs = np.zeros((8, 88))
    probs[:, [29, 44, 48, 53]] = [0.8, 0.5, 0.52, 0.9]
    voice = np.zeros_like(probs)
    voice[:, 53] = 0.85
    assert separate_parts(probs, voice) == [[74, 69, 65, 50]] * 8


def test_persistence_and_filters(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "DATA", tmp_path)
    home = tmp_path / "study"
    home.mkdir()
    (home / "peaks.json").write_text("[]")
    p = study()
    main.persist(p)
    client = TestClient(main.app)
    p.title = "Edited"
    assert client.put("/api/project/study", json=p.model_dump()).status_code == 200
    assert client.get("/api/project/study").json()["project"]["title"] == "Edited"
    assert client.get("/api/media/study/project.json").status_code == 404
    assert (
        client.put(
            "/api/project/study", headers={"Origin": "https://example.org"}, json=p.model_dump()
        ).status_code
        == 403
    )
