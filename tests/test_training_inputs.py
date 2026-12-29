import json

import numpy as np
import pytest
from scipy.io import wavfile

from analysis.accuracy.corpus import freeze
from analysis.accuracy.training_inputs import recordings, train_fingerprint
from server import audio
from server.music import Bar, Note, Project


def fixture(tmp_path, *, identity="other", duration=2, verified=True, split="train", lock=True):
    reference = Project(
        id="study",
        title="fixture",
        key="C major",
        meter="2/4",
        tuning=415,
        bpm=120,
        duration=duration,
        starts=[0, 1, 2],
        bars=[
            Bar(
                parts=[
                    [Note(p="C5", d=8, tie=True)],
                    [Note(p="R", d=8)],
                    [Note(p="R", d=8)],
                    [Note(p="C3", d=8)],
                ],
                pulse=[0.61],
            ),
            Bar(
                parts=[
                    [Note(p="C5", d=4), Note(p="C5", d=4)],
                    [Note(p="R", d=8)],
                    [Note(p="R", d=8)],
                    [Note(p="R", d=8)],
                ]
            ),
        ],
    )
    (tmp_path / "train.json").write_text(reference.model_dump_json())
    reference.title = identity
    (tmp_path / "holdout.json").write_text(reference.model_dump_json())
    wavfile.write(tmp_path / "train.wav", 48000, np.full(96000, 16384, dtype=np.int16))
    # This is deliberately not a readable WAV. It must never enter the decoder.
    (tmp_path / "holdout.wav").write_bytes(identity.encode())
    manifest = dict(
        protocol="unit",
        modes=["automatic"],
        performances=[
            dict(
                work="training",
                recording="t",
                audio="train.wav",
                reference="train.json",
                split=split,
                verified=verified,
            ),
            dict(
                work=identity,
                recording="unused",
                audio="holdout.wav",
                reference="holdout.json",
                split="test",
                verified=True,
            ),
        ],
    )
    path = tmp_path / "manifest.json"
    path.write_text(json.dumps(manifest))
    if lock:
        freeze(path)
    return path


def test_beat_alignment_attacks_tie_and_train_only(tmp_path, monkeypatch):
    monkeypatch.setattr(audio, "MODEL", tmp_path / "missing")
    ((mix, voice, target, attacks, edges, tuning),) = recordings(fixture(tmp_path))
    assert mix.shape == (44100,) and mix.dtype == np.float32
    assert mix[22050] == pytest.approx(0.5, abs=0.001)
    assert voice is None and tuning == 415
    assert target.shape == attacks.shape == (16, 4)
    assert np.all(target[:8, :] == [72, 0, 0, 48]) and np.all(target[8:, :] == [72, 0, 0, 0])
    assert np.count_nonzero(attacks) == 3
    assert attacks[0, 0] == 72 and attacks[0, 3] == 48 and attacks[12, 0] == 72
    assert edges.shape == (17,) and edges[[0, 4, 8, 16]].tolist() == [0, 0.61, 1, 2]


def test_demucs_resampled_stereo_and_stereo_channel_mix(tmp_path, monkeypatch):
    path = fixture(tmp_path, lock=False)
    stereo = np.tile(np.array([0.5, 0], dtype=np.float32), (44100, 1))
    wavfile.write(tmp_path / "train.wav", 22050, stereo)
    freeze(path)
    monkeypatch.setattr(audio, "MODEL", path)

    def fake_separate(samples, progress):
        assert samples.shape == (88200, 2)
        assert samples.dtype == np.float32
        assert np.all(samples[:, 1] == 0)
        return samples[::2, 0]

    monkeypatch.setattr(audio, "separate", fake_separate)
    mix, voice, *_ = next(recordings(path))
    assert np.all(mix == 0.25) and voice.shape == mix.shape
    assert voice[20000] == pytest.approx(0.5, abs=0.001)


def test_fingerprint_independent_of_test_recording(tmp_path):
    path = fixture(tmp_path)
    key = train_fingerprint(path)
    path.with_suffix(".lock").unlink()
    assert train_fingerprint(fixture(tmp_path, identity="replaced")) == key
    (tmp_path / "train.wav").write_bytes(b"changed")
    with pytest.raises(ValueError, match="changed"):
        next(recordings(path))
    path.with_suffix(".lock").unlink()
    freeze(path)
    assert train_fingerprint(path) != key


@pytest.mark.parametrize(
    ("kwargs", "error"),
    [
        (dict(lock=False), "frozen"),
        (dict(verified=False, lock=False), "verified"),
        (dict(duration=3), "duration"),
        (dict(split="dev"), "No verified train"),
    ],
)
def test_reject_inappropriate_inputs(tmp_path, kwargs, error):
    with pytest.raises(ValueError, match=error):
        next(recordings(fixture(tmp_path, **kwargs)))


def test_missing_verification_or_invalid_labels_fail_before_audio_decode(tmp_path, monkeypatch):
    path = fixture(tmp_path, lock=False)
    obj = json.loads(path.read_text())
    del obj["performances"][0]["verified"]
    path.write_text(json.dumps(obj))
    with pytest.raises(ValueError, match="verified"):
        next(recordings(path))
    path = fixture(tmp_path, lock=False)
    p = Project.model_validate_json((tmp_path / "train.json").read_text())
    p.bars[-1].parts[0][0].p = "D5"
    (tmp_path / "train.json").write_text(p.model_dump_json())
    freeze(path)
    monkeypatch.setattr(wavfile, "read", lambda *_: pytest.fail("Premature audio decode"))
    with pytest.raises(ValueError, match="tie"):
        next(recordings(path))


def test_misaligned_stem_stops_training(tmp_path, monkeypatch):
    path = fixture(tmp_path)
    monkeypatch.setattr(audio, "MODEL", path)
    monkeypatch.setattr(audio, "separate", lambda *_: np.zeros(9))
    with pytest.raises(ValueError, match="misaligned"):
        next(recordings(path))
