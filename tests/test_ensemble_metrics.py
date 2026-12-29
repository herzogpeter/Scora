import numpy as np
import pytest
from scipy.io import wavfile

from server.ensemble import EnsembleNote, EnsembleScore, Measure, Track
from server.ensemble_metrics import compare, recording_agreement


def score():
    return EnsembleScore(
        tracks=[Track(id="a", name="A"), Track(id="b", name="B")],
        bars=[Measure(notes=[EnsembleNote(track="a", pitch=69, start=0, duration=2)])],
    )


def test_symbols_and_duplicates():
    p, q = score(), score()
    assert compare(p, q)["f1"] == 1
    p.bars[0].notes.append(EnsembleNote(track="a", pitch=69, start=0, duration=2, voice=2))
    assert compare(p, q) == dict(
        matched=1, estimated=2, reference=1, precision=0.5, recall=1.0, f1=2 / 3
    )
    q.bars[0].notes.clear()
    assert compare(p, q)["f1"] == 0
    p.bars[0].notes.clear()
    assert compare(p, q)["f1"] is None


@pytest.mark.parametrize(
    "field,value", [("track", "b"), ("pitch", 70), ("cents", 20), ("duration", 1), ("start", 0.5)]
)
def test_wrong_symbol(field, value):
    p, q = score(), score()
    setattr(p.bars[0].notes[0], field, value)
    assert compare(p, q)["matched"] == 0


def test_staff_order_not_ids_and_sounding_pitch():
    p, q = score(), score()
    p.tracks[0].id = p.bars[0].notes[0].track = "different"
    p.bars[0].notes[0].pitch = 68
    p.bars[0].notes[0].cents = 100
    p.bars[0].notes[0].offset = 0.2
    assert compare(p, q)["f1"] == 1
    p.tracks.reverse()
    assert compare(p, q)["f1"] == 0
    p.tracks.pop()
    with pytest.raises(ValueError, match="staff"):
        compare(p, q)
    p.bars.append(Measure(start=2, end=4))
    with pytest.raises(ValueError, match="bar"):
        compare(p, q)


def test_recording_support_and_cache_invalidation(tmp_path):
    p = score()
    assert recording_agreement(p, tmp_path) is None
    path = tmp_path / "audio.wav"
    audio = np.zeros(44100, dtype=np.int16)
    audio[:22050] = 10000 * np.sin(2 * np.pi * 415 * np.arange(22050) / 22050)
    wavfile.write(path, 22050, audio)
    assert recording_agreement(p, tmp_path) < 30
    p.tuning = 415
    assert recording_agreement(p, tmp_path) > 90
    p.bars[0].notes[0].start = 2
    assert recording_agreement(p, tmp_path) == 0
    p.bars[0].notes[0].start = 0
    wavfile.write(path, 22050, np.zeros(22050, dtype=np.int16))
    assert recording_agreement(p, tmp_path) == 0
    p.tracks[0].family = "drums"
    assert recording_agreement(p, tmp_path) is None
