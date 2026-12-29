import json

import numpy as np
import pytest
from scipy.io import wavfile

from analysis.accuracy import four_drafts as four
from server.music import Bar, Note, Project


def score():
    return Project(
        id="study",
        title="test",
        meter="2/4",
        key="C major",
        tuning=440,
        bpm=120,
        starts=[0, 1],
        duration=1,
        bars=[
            Bar(
                parts=[
                    [Note(p="R", d=8)],
                    [Note(p="G4", d=4, tie=True), Note(p="G4", d=4)],
                    [Note(p="D4", d=8)],
                    [Note(p="G2", d=4), Note(p="C3", d=4, confidence=0.3)],
                ]
            )
        ],
    )


def test_ties_staff_exchange_and_shift():
    p = score()
    t = np.arange(0.005, 1, 0.01)
    a, attacks = four.profiles(p, t)
    assert attacks["Violin I"] == 1
    q = p.model_copy(deep=True)
    q.bars[0].parts[1], q.bars[0].parts[2] = q.bars[0].parts[2], q.bars[0].parts[1]
    q.bars[0].parts[3][1].shift = 0.4
    b, _ = four.profiles(q, t)
    delta = four.difference(p, q, a, b)
    assert delta["violin_exchange_seconds"] == 1
    assert delta["agreement"]["Soprano"] is None
    assert delta["agreement"]["Basso continuo"] == 0.95
    assert delta["rhythm_bars_by_staff"]["Basso continuo"] == [1]
    assert not delta["moved_boundaries"]


def test_matching_and_mismatched_sources(tmp_path, monkeypatch):
    from server import main

    monkeypatch.setattr(main, "DATA", tmp_path)
    monkeypatch.setattr(four.audio, "DATA", tmp_path)
    monkeypatch.setattr(four, "BASE", tmp_path)
    rows = []
    for i in range(4):
        p = score()
        p.id = str(i) * 32
        if i == 3:
            p.bars[0].parts[3][1].locked = True
        folder = tmp_path / p.id
        folder.mkdir()
        path = folder / "project.json"
        path.write_text(p.model_dump_json())
        (folder / "peaks.json").write_text("[]")
        recording = folder / "audio.wav"
        wavfile.write(recording, 1000, np.zeros(1000, dtype=np.int16))
        rows.append(
            dict(project=p.id, score_sha256=four.checksum(path), audio_sha256=four.checksum(recording))
        )
    (tmp_path / "phases").mkdir()
    (tmp_path / "phases/retake.json").write_text(json.dumps(dict(projects=rows[:3])))
    report = four.collect(p.id)
    assert len(report["pairs"]) == 6
    assert report["projects"][2]["low_confidence"] == 1
    assert report["projects"][3]["uncertain_fraction"] is None
    assert "Transcription accuracy is unverified" in four.markdown(report)
    json.dumps(report, allow_nan=False)
    recording.write_bytes(b"other")
    with pytest.raises(ValueError, match="recordings differ"):
        four.collect(p.id)
    with pytest.raises(ValueError, match="distinct"):
        four.collect(rows[0]["project"])
