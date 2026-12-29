import numpy as np
import pytest

from server import audio, band, lines, percussion
from server.performance import Hit
from server.profiles import tracks


def hit(pitch, at=0, confidence=0.85):
    return Hit(at, at + 0.5, pitch, "", confidence)


def tone(pitch, decay=0.25):
    t = np.arange(audio.SR) / audio.SR
    freq = 440 * 2 ** ((pitch - 69) / 12)
    return (0.15 * np.sin(2 * np.pi * t * freq) * np.exp(-t * decay)).astype("float32")


@pytest.mark.parametrize(
    "profile,expected",
    [
        ("rock", {"lead", "bass", "eg"}),
        ("pop", {"lead", "bass", "keys"}),
        ("jazz", {"reed", "db", "keys"}),
        ("electronic", {"synth", "sub", "pad"}),
        ("folk", {"lead", "vn1", "gtr"}),
    ],
)
def test_band_roles_and_nonduplication(profile, expected, monkeypatch):
    evidence = [hit(n) for n in (40, 60, 66, 76)]
    monkeypatch.setattr(band, "_pitched", lambda *_: evidence)
    monkeypatch.setattr(percussion, "drums", lambda *args, **kwargs: [])
    y = sum(tone(h.pitch) for h in evidence)
    result = band.detect(y, 440, profile)
    assert {h.track for h in result} == expected
    assert sorted(h.pitch for h in result) == [40, 60, 66, 76]
    assert all(0 < h.confidence < 0.85 for h in result)
    assert not any(h.track for h in evidence)


def test_isolated_sources_and_residual_leakage(monkeypatch):
    stems = dict(vocals=tone(72), bass=tone(43), other=tone(63), drums=np.zeros(audio.SR))
    groups = {
        id(stems["vocals"]): [hit(72)],
        id(stems["bass"]): [hit(43)],
        id(stems["other"]): [hit(63), hit(72, 0.012), hit(43, 0.04)],
    }
    monkeypatch.setattr(band, "_pitched", lambda source, *_: groups[id(source)])

    def percussion_probe(src, isolated):
        assert isolated and src is stems["drums"]
        return [Hit(0.15, 0.21, 38, "kit", 0.8)]

    monkeypatch.setattr(percussion, "drums", percussion_probe)
    result = band.detect(sum(stems.values()), 440, "rock", stems=stems)
    assert {(h.track, h.pitch) for h in result} == {("lead", 72), ("bass", 43), ("eg", 63), ("kit", 38)}


def test_pop_timbre_prefers_bright_staggered_plucks(monkeypatch):
    parts = {t.id: t for t in tracks("pop")}
    monkeypatch.setattr(lines, "features", lambda *_: lines.Color(0.45, 0.62, 0.32))
    result = list(band._comping([hit(60), hit(64, 0.04)], "pop", parts, tone(60), 440, None))
    assert [h.track for h in result] == ["gtr", "gtr"]


def test_weak_partial_with_matching_decay():
    notes = [hit(57), hit(69, confidence=0.54)]
    for decay, expected in [(0.25, [57]), (5, [69, 57])]:
        y = tone(57) + 0.26 * tone(69, decay)
        assert [h.pitch for h in band._independent(notes, y, 440)] == expected


def test_real_stem_decode_no_invented_voice():
    silent = np.zeros(audio.SR, dtype="float32")
    stems = dict(vocals=silent, other=tone(64), bass=tone(40), drums=silent)
    result = band.detect(sum(stems.values()), 440, "rock", stems=stems)
    assert {(h.pitch, h.track) for h in result} == {(64, "eg"), (40, "bass")}


def test_silence_and_unknown_profiles():
    for profile in band.BANDS:
        assert band.detect(np.zeros(audio.SR), 440, profile) == []
    with pytest.raises(ValueError):
        band.detect(np.zeros(audio.SR), 440, "chamber")
