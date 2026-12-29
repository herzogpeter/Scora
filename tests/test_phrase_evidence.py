"""Edited notation against isolated diagnostic tones in the saved mix."""

import json

import numpy as np

from server.audio import SR, save_wav
from server.ensemble import EnsembleNote, EnsembleScore, Measure
from server.phrase_evidence import evidence
from server.profiles import INSTRUMENTS


def tone(folder, a, b, hz=440):
    t = np.arange(4 * SR) / SR
    save_wav(folder / "audio.wav", 0.3 * np.sin(2 * np.pi * hz * t) * (t >= a) * (t < b))


def note(name, start, duration, track="vn1", pitch=69, **kw):
    return EnsembleNote(id=name, start=start, duration=duration, track=track, pitch=pitch, **kw)


def score(first, second):
    return EnsembleScore(
        tracks=[INSTRUMENTS[k] for k in ("vn1", "s", "kit", "timp")],
        bars=[
            Measure(notes=first),
            Measure(start=2, end=4, notes=second, pulses=[0.4, 0.6, 0.8], swing=0.625),
        ],
    )


def test_swing_pulses_offset_tuning_and_staff(tmp_path):
    doc = score(
        [note("other", 0, 1)],
        [
            note("right", 0, 1, offset=0.5, cents=30),
            note("wrong", 0, 1, pitch=65, offset=0.5),
            note("early", 0, 1, track="s"),
            note("late", 0, 1.5, track="s", offset=0.5),
        ],
    )
    doc.tuning = 415
    # First beat is .8 s long and the second eighth begins at 62.5%.
    tone(tmp_path, 2.5, 2.8, 415 * 2 ** (0.30 / 12))
    before = doc.model_dump()
    rows = evidence(doc, tmp_path, 1, 1)
    json.dumps(rows, allow_nan=False)
    assert all(r["bar"] == 1 for r in rows)
    right, wrong, early, late = rows
    assert right["id"] == "right" and right["pitch"] > 0.85 and wrong["pitch"] < 0.1
    assert right["onset"] > 0.8 and early["onset"] < 0.1
    assert right["release"] > 0.8 and late["release"] < 0.1
    assert 0 <= right["staff"] <= 1 and early["staff"] is None
    assert before == doc.model_dump()


def test_tie_is_continuity_across_selection(tmp_path):
    doc = score([note("in", 3, 1, tie=True)], [note("out", 0, 1)])
    tone(tmp_path, 1.5, 2.8)
    assert evidence(doc, tmp_path, 0, 1)[0]["release"] > 0.9
    assert evidence(doc, tmp_path, 1, 1)[0]["onset"] > 0.9
    doc.bars[0].notes[0].tie = False
    assert evidence(doc, tmp_path, 1, 1)[0]["onset"] < 0.1


def test_missing_audio_percussion_and_unsupported_windows(tmp_path):
    doc = score(
        [note("x", 0, 1)],
        [
            note("click", 0, 1, track="kit"),
            note("drum", 0, 1, track="timp"),
            note("high", 0, 1, pitch=127),
            note("tiny", 0, 0.0001),
        ],
    )
    assert evidence(doc, tmp_path, 0, 1) == []
    (tmp_path / "audio.wav").write_bytes(b"bad")
    assert evidence(doc, tmp_path, 0, 1) == []
    tone(tmp_path, 1.5, 2.8)
    assert evidence(doc, tmp_path, 1, 1) == []
    assert evidence(doc, tmp_path, -1, 1) == []
    assert evidence(doc, tmp_path, 2, 1) == []


def test_no_model_keeps_pitch_and_audio_replacement_invalidates_cache(tmp_path, monkeypatch):
    monkeypatch.setenv("SCORA_INSTRUMENT_MODEL", str(tmp_path / "missing.npz"))
    doc = score([note("x", 0, 1)], [])
    tone(tmp_path, 0, 0.5)
    (row,) = evidence(doc, tmp_path, 0, 1)
    assert row["staff"] is None and row["pitch"] > 0.9
    # Replace the recording atomically to preserve the mapped earlier file.
    (tmp_path / "audio.wav").rename(tmp_path / "prior.wav")
    tone(tmp_path, 0, 0.5, 320)
    assert evidence(doc, tmp_path, 0, 1)[0]["pitch"] < 0.1
