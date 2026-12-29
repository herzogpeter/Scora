import numpy as np
import pytest
from pydantic import ValidationError
from scipy.io import wavfile

from server import audio, recordings
from server.ensemble import Measure
from server.performance import Hit
from server.recognition import write_events


def test_local_master_preserves_native_rate_and_opposite_channels(tmp_path):
    t = np.arange(48000) / 48000
    y = (10000 * np.sin(2 * np.pi * 440 * t)).astype(np.int16)
    wavfile.write(tmp_path / "upload", 48000, np.stack([y, -y], axis=1))
    mix, stereo = recordings.pcm(tmp_path, preserve=True)
    data = (tmp_path / "source.flac").read_bytes()
    assert data[:4] == b"fLaC"
    assert int.from_bytes(data[18:21], "big") >> 4 == 48000
    assert stereo.shape == (audio.SR, 2) and abs(mix).max() > 0.1


def test_clock_hypotheses_are_bounded_and_meter_diverse():
    y = np.zeros(audio.SR * 10)
    for k in range(20):
        i = k * audio.SR // 2
        y[i : i + 80] = 1 if k % 4 == 0 else 0.3
    options = recordings.clocks(y)
    assert 2 <= len(options) <= 6
    assert len({v["meter"] for v in options}) >= 2
    assert all(25 <= v["bpm"] <= 240 and 0 <= v["first"] < 10 for v in options)
    assert recordings.clocks(np.zeros(audio.SR)) == []


def test_written_attack_uses_inverse_beats():
    with pytest.raises(ValidationError):
        Measure(pulses=[0.25, 0.5, 0.5])
    b = Measure(start=0, end=4, pulses=[0.1, 0.44, 0.8])
    write_events([b], [Hit(0.4, 1.76, 64, "cl", 0.6)], 4)
    assert (b.notes[0].start, b.notes[0].duration) == (1, 1)
