import json

import numpy as np
import pytest
from fastapi.testclient import TestClient

from server import audio, studio
from server.ensemble import EnsembleNote, EnsembleScore, Measure, Symbol
from server.ensemble_export import midi_bytes, xml_bytes
from server.guide import transpose
from server.main import app
from server.profiles import tracks


def source():
    return EnsembleScore(
        profile="solo",
        tracks=tracks("solo"),
        bars=[
            Measure(
                start=i * 2,
                end=i * 2 + 2,
                notes=[EnsembleNote(start=0, pitch=69, track="solo", duration=3)],
            )
            for i in range(2)
        ],
    )


@pytest.mark.parametrize("encode", [xml_bytes, midi_bytes])
def test_local_comparison_is_non_destructive_and_copy_is_separate(monkeypatch, tmp_path, encode):
    monkeypatch.setattr(audio, "DATA", tmp_path)
    raw = tmp_path / "take"
    raw.mkdir()
    t = np.arange(audio.SR * 4) / audio.SR
    y = 0.1 * np.sin(2 * np.pi * 440 * t) * (t % 2 < 1.5)
    audio.save_wav(raw / "audio.wav", y)
    (raw / "detections.json").write_text("{}")
    draft = studio.create(source(), raw)
    client = TestClient(app)
    target = "/api/ensemble/guide"
    data = dict(options=json.dumps({"anchors": {"1": 0, "3": 4}, "transpose": 0}))
    files = {"file": ("guide", encode(draft)), "draft": ("draft.json", draft.model_dump_json())}
    response = client.post(target, data=data, files=files)
    assert response.status_code == 200, response.text[:280]
    result = response.json()
    aligned = result["aligned"]
    assert aligned["assisted"] and not aligned["captured"]
    assert aligned["bars"][-1]["end"] == 4
    assert len(studio.scores()) == 1
    assert (
        client.post(
            target + "/copy", json={"aligned": draft.model_dump(), "source": draft.id}
        ).status_code
        == 422
    )
    saved = client.post(target + "/copy", json=dict(source=draft.id, aligned=aligned))
    assert saved.status_code == 200
    copy = EnsembleScore.model_validate(saved.json())
    assert copy.id != draft.id and copy.assisted and copy.audio and not copy.captured
    folder = studio.directory(copy.id)
    assert (folder / "audio.wav").read_bytes() == (raw / "audio.wav").read_bytes()
    assert not (folder / "detections.json").exists()
    assert studio.read(studio.directory(draft.id)) == draft
    assert len(studio.scores()) == 2
    assert client.post(target, files={**files, "file": ("bad", b"oops")}, data=data).status_code == 422
    assert (
        client.post(
            target, files=files, data={"options": json.dumps({"anchors": {"5": 3}})}
        ).status_code
        == 422
    )
    assert studio.read(studio.directory(draft.id)) == draft


def test_transpose_moves_sounding_pitch_key_and_bass_spelling_only():
    guide = source()
    guide.tracks.append(next(t for t in tracks("pop") if t.id == "kit"))
    first = guide.bars[0]
    first.notes.append(EnsembleNote(track="kit", start=0, pitch=36, duration=0.25))
    first.chords = [Symbol(start=0, symbol="C7/G")]
    out = transpose(guide, 2).bars[0]
    assert out.key == "D major" and out.chords[0].symbol == "D7/A"
    assert [n.pitch for n in out.notes] == [71, 36]
    assert first.key == "C major" and first.notes[0].pitch == 69
    first.notes[0].pitch = 125
    with pytest.raises(ValueError, match="MIDI range"):
        transpose(guide, 3)
