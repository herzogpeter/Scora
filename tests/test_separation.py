"""Regression fixtures for pitch-guided string discrimination and edited grids."""

import numpy as np
import pytest
from scipy.io import wavfile

from server import audio
from server.music import Bar, Note, Project
from server.strings import harmonic_evidence, write_strings

TUNING = 415


def mixture(seconds=2):
    time = np.arange(round(seconds * audio.SR)) / audio.SR
    signal = np.zeros_like(time)
    # Two bowed lines, a stronger bass, and a trace of the soprano.
    for pitch, volume in ((50, 0.24), (65, 0.16), (69, 0.13), (74, 0.018)):
        hz = TUNING * 2 ** ((pitch - 69) / 12)
        for h in (1, 2, 3, 4):
            signal += volume * np.sin(2 * np.pi * time * h * hz) / h
    return signal.astype(np.float32)


def test_harmonic_fit_recovers_inner_part_and_rejects_vocal_bleed():
    ensemble = np.zeros((8, 88))
    # The model misses the F and prefers a spurious E.
    ensemble[:, np.array([50, 64, 65, 69, 74]) - 21] = [0.79, 0.24, 0.12, 0.64, 0.87]
    vocal = np.zeros_like(ensemble)
    vocal[:, 74 - 21] = 0.85
    expected = [[74, 69, 65, 50]] * 8
    assert audio.separate_parts(ensemble, vocal) != expected
    evidence = harmonic_evidence(mixture(), np.linspace(0, 2, 9), TUNING, audio.SR)
    assert audio.separate_parts(ensemble, vocal, evidence) == expected
    bars = audio.quantize(
        (ensemble, np.zeros_like(ensemble), 0.25),
        (vocal, np.zeros_like(vocal), 0.25),
        1,
        16,
        0.125,
        2,
        "D minor",
        audio=mixture(),
        tuning=TUNING,
    )
    voice, upper, lower, bass = [part[0] for part in bars[0].parts]
    assert [n.p for n in (voice, upper, lower, bass)] == ["D5", "A4", "F4", "D3"]
    assert 0 < lower.confidence < upper.confidence < 1
    assert 0 < voice.confidence <= 1 and 0 < bass.confidence <= 1


@pytest.mark.parametrize("samples", [512, audio.SR * 6])
def test_audition_stems_preserve_duration_and_favor_target_pitches(tmp_path, samples):
    y = mixture(samples / audio.SR)
    bar = Bar(parts=[[Note(p=p, d=16)] for p in ("D5", "A4", "F4", "D3")])
    write_strings(tmp_path, y, [bar], [0, samples / audio.SR], TUNING, audio.SR, lambda *_: None)
    for violin, target, bleed in [(1, 69, 65), (2, 65, 69)]:
        sr, out = wavfile.read(tmp_path / f"violin{violin}.wav")
        assert sr == audio.SR and len(out) == samples
        if samples > sr:
            fft = np.abs(np.fft.rfft(out))

            def strength(p):
                center = round(samples * TUNING * 2 ** ((p - 69) / 12) / sr)
                return np.max(fft[center - 2 : center + 3])

            assert strength(target) > 10 * strength(bleed)


def test_repeat_pass_respects_manually_aligned_boundaries(tmp_path, monkeypatch):
    bar = Bar(parts=[[Note(p="R", d=16)] for _ in range(4)])
    project = Project(
        id="study",
        title="Unequal bars",
        bars=[bar, bar],
        bpm=120,
        key="C major",
        meter="4/4",
        tuning=TUNING,
        starts=[0, 1, 4],
        duration=4,
    )

    def predict(*args):
        probs = np.zeros((400, 88))
        probs[:100, 69 - 21] = 0.86
        probs[100:, 71 - 21] = 0.91
        return probs, np.zeros_like(probs), 0.01

    monkeypatch.setattr(audio, "predict", predict)
    audio.save_wav(tmp_path / "audio.wav", mixture(4))
    bars = audio.reassign(tmp_path, project)
    assert [[n.p for n in bar.parts[0]] for bar in bars] == [["A4"], ["B4"]]
    assert all(n.confidence is None for bar in bars for n in bar.parts[2])
    assert project.bars[0].parts[0][0].p == "R"
    assert not (tmp_path / "project.json").exists()
