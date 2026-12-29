import io

import mido
import numpy as np
import pytest
from fastapi.testclient import TestClient

from server import audio, recognition, studio
from server.arrangement import Arrangement, arrange
from server.audition import plan
from server.ensemble import EnsembleNote, EnsembleScore, Measure
from server.ensemble_export import PPQ, midi_bytes
from server.main import app
from server.performance import Hit
from server.profiles import tracks
from server.pulse import warp


@pytest.mark.parametrize(
    "meter,pulses",
    [("4/4", []), ("4/4", [0.16, 0.52, 0.68]), ("6/8", [0.13, 0.39, 0.6, 0.71, 0.82]), ("1/4", [])],
)
def test_pulse_round_trip(meter, pulses):
    bar = Measure(meter=meter, pulses=pulses)
    for q in np.linspace(0, bar.quarters, 101):
        assert warp(bar, warp(bar, q), True) == pytest.approx(q)


def test_performed_swing_then_pulse_in_midi_and_playback():
    n = EnsembleNote(track="solo", pitch=62, start=0.5, duration=0.5)
    b = Measure(pulses=[0.2, 0.49, 0.77], swing=0.625, notes=[n])
    p = EnsembleScore(tracks=tracks("solo"), bars=[b])
    # .625 quarters * .8 local beat size = .5 performed quarter.
    event = plan(p)["events"][0]
    assert event["start"] == pytest.approx(0.25)
    assert event["end"] == pytest.approx(0.4)
    midi = mido.MidiFile(file=io.BytesIO(midi_bytes(p)))
    note = next(m for m in midi.tracks[1] if m.type == "note_on")
    assert note.time == PPQ // 2
    new = arrange(Arrangement(score=p, first=1, last=1, meter="3/4"))
    assert new.bars[0].pulses == [] and p.bars[0].pulses


def test_pulse_inverted_by_notation():
    b = Measure(start=0, end=4, pulses=[0.15, 0.5, 0.7])
    recognition.write_events([b], [Hit(0.6, 2.8, 71, "fl", 0.9)], 4)
    assert b.notes[0].start == 1 and b.notes[0].duration == 2


@pytest.fixture
def loaded(tmp_path, monkeypatch):
    monkeypatch.setattr(audio, "DATA", tmp_path / "data")
    monkeypatch.setattr(recognition, "recognize", lambda *a, **kw: [Hit(0.4, 0.8, 68, "solo", 0.8)])
    mix = np.zeros(audio.SR * 4, np.float32)
    p = recognition.decode(mix, "solo", folder=tmp_path)
    audio.save_wav(tmp_path / "audio.wav", mix)
    p = studio.create(p, tmp_path)
    monkeypatch.setattr(recognition, "recognize", lambda *a, **kw: pytest.fail("Unexpected model call"))
    return p


def post(score, **kwargs):
    data = dict(score=score.model_dump(), bpm=120, first=0, align=False, subdivision=4)
    data.update(kwargs)
    return TestClient(app).post("/api/ensemble/regrid", json=data)


def test_regrid_reuses_raw_events_and_preserves_document(loaded):
    before = studio.load(loaded.id)
    loaded.title = "New title"
    loaded.accepted = ["choice"]
    response = post(loaded, subdivision=5, later_bar=2, later_time=2.4)
    assert response.status_code == 200, response.text
    p = EnsembleScore.model_validate(response.json())
    assert (p.id, p.title, p.revision, p.accepted) == (
        loaded.id,
        loaded.title,
        loaded.revision,
        loaded.accepted,
    )
    assert p.bars[1].start == 2.4
    assert p.bars[0].notes[0].start == pytest.approx(0.6)
    again = post(p, meter="3/4", bpm=90, subdivision=5)
    assert again.status_code == 200, again.text
    assert again.json()["bars"][0]["meter"] == "3/4"
    assert post(loaded).status_code == 200
    assert studio.load(loaded.id) == before
    for name in ("regrids.txt", "detections.json"):
        assert TestClient(app).get(f"/api/ensemble/media/{loaded.id}/{name}").status_code == 404


@pytest.mark.parametrize("change", ["pitch", "locked", "remove", "staff", "offset", "chord", "stale"])
def test_does_not_overwrite_manual_edits(loaded, change):
    note = loaded.bars[0].notes[0]
    if change == "pitch":
        note.pitch += 1
    elif change == "locked":
        note.locked = True
    elif change == "remove":
        loaded.bars[0].notes.clear()
    elif change == "staff":
        loaded.tracks[0].name = "Reed"
    elif change == "offset":
        note.offset = 0.01
    elif change == "chord":
        loaded.bars[0].section = "Recap"
    else:
        loaded.revision += 1
    assert post(loaded).status_code == 409


def test_old_recording_and_bad_anchors(loaded):
    for invalid in [
        dict(bpm=14),
        dict(later_bar=2, later_time=7),
        dict(later_time=1),
        dict(meter="5/5"),
    ]:
        assert post(loaded, **invalid).status_code == 422
    assert post(loaded, first=3).status_code == 422
    loaded.captured = False
    assert post(loaded).status_code == 422
