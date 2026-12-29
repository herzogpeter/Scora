import numpy as np

from analysis.accuracy import bank_probe
from analysis.accuracy.genre_cases import PROBES, fixture


def test_bank_evaluation_uses_mix_only(monkeypatch):
    audio, reference = fixture(PROBES["orchestra"])
    stereo = np.stack((audio, audio), axis=1)
    monkeypatch.setattr(bank_probe, "build", lambda: (stereo, reference))
    called = []

    def decode(y, profile, **kwargs):
        called.append(profile)
        assert "isolated" not in kwargs and "parts" not in kwargs
        assert np.array_equal(y, audio)
        return None

    monkeypatch.setattr(bank_probe, "decode", decode)
    monkeypatch.setattr(bank_probe, "written_events", lambda output: [])
    assert bank_probe.run()["exact"]["reference"] == 48
    assert called == ["orchestra"]
