from dataclasses import replace

import numpy as np
import pytest

from server.audio import SR
from server.performance import Hit
from server.profiles import INSTRUMENTS, tracks
from server.unisons import recover

SOURCE = Hit(0, 1, 69, "vn1", 0.82)
PAIR = [INSTRUMENTS["vn1"], INSTRUMENTS["vn2"]]


def fixture(delta=2, vibrato=0, harmonic=True):
    t = np.arange(SR) / SR

    def voice(freq, depth):
        phase = 2 * np.pi * freq * t + depth * np.sin(2 * np.pi * 5 * t)
        base = np.sin(phase)
        if harmonic:
            base += 0.45 * np.sin(2 * phase) + 0.25 * np.sin(3 * phase)
        return base

    a, b = voice(440, 0), voice(440 + delta, vibrato)
    return np.stack([a + 0.4 * b, b + 0.4 * a], axis=1).astype(np.float32) * 0.3


@pytest.mark.parametrize("delta,depth", [(2, 0), (-3, 0), (0, 1.3)])
def test_stereo_unison_needs_multiple_independent_partials(delta, depth):
    stereo = fixture(delta, depth)
    y = stereo.mean(axis=1)
    result = recover([SOURCE], PAIR, y, 440, stereo)
    assert len(result) == 2
    assert result[0] is SOURCE
    double = result[1]
    assert double.pitch == SOURCE.pitch and double.track == "vn2"
    assert double.start == SOURCE.start and double.end == SOURCE.end
    assert double.technique == "possible unison" and double.confidence < 0.5
    assert recover(result, PAIR, y, 440, stereo) == result


def test_never_duplicate_mono_noise_neighbour_or_single_fundamental():
    stereo = fixture()
    y = stereo.mean(axis=1)
    for pair in (
        None,
        np.stack([y, y], axis=1),
        np.stack([y, -0.3 * y], axis=1),
        fixture(0),
        np.random.default_rng(2).normal(size=stereo.shape),
        fixture(26),
        fixture(harmonic=False),
    ):
        assert recover([SOURCE], PAIR, y, 440, pair) == [SOURCE]


def test_occupied_and_overtones_veto_pitch():
    stereo = fixture()
    y = stereo.mean(axis=1)
    occupied = Hit(0.7, 1, 60, "vn2", 0.7)
    assert recover([SOURCE, occupied], PAIR, y, 440, stereo) == [SOURCE, occupied]
    assert recover([SOURCE], PAIR, y, 440, stereo[:100]) == [SOURCE]
    for pitch in (57, 69):
        lower = Hit(0, 1, pitch, "vc", 0.8)
        assert len(recover([SOURCE, lower], PAIR + [INSTRUMENTS["vc"]], y, 440, stereo)) == 2


def test_orchestral_choice_requires_context_even_if_spatial_support_is_strong():
    stereo = np.pad(fixture(), ((SR, SR), (0, 0)))
    y = stereo.mean(axis=1)
    h = replace(SOURCE, start=1, end=2)
    parts = tracks("orchestra") + [INSTRUMENTS["vn1"].model_copy(update={"id": "vn1_2"})]
    assert recover([h], parts, y, 440, stereo) == [h]

    def line(track):
        return [Hit(0.6, 1, 67, track, 0.75), Hit(2, 2.35, 71, track, 0.75)]

    found = recover([h] + line("vn1_2"), parts, y, 440, stereo)
    assert [n.track for n in found if n.technique] == ["vn1_2"]
    tied = [h] + line("vn1_2") + line("fl")
    assert len(recover(tied, parts, y, 440, stereo)) == len(tied)
    assert len(recover([h, Hit(1, 2, 57, "hp", 0.91)] + line("fl"), parts, y, 440, stereo)) == 4


def test_resolved_mono_unison_requires_two_grounded_neighbors():
    pair = np.pad(fixture(4.6).mean(axis=1), (SR, SR))
    h = replace(SOURCE, start=1, end=2)
    hits = [Hit(0.45, 1, 65, "vn2", 0.6), h, Hit(2, 2.4, 72, "vn2", 0.7)]
    assert len(recover(hits, PAIR, pair, 440)) == 4
    assert len(recover(hits, PAIR, pair, 440, np.stack([pair, pair], axis=1))) == 4
    assert len(recover(hits[:2], PAIR, pair, 440)) == 2
    t = np.arange(SR) / SR
    theta = 2 * np.pi * 440 * t + 1.3 * np.sin(2 * np.pi * 5 * t)
    vibrato = sum(np.sin(k * theta) / k for k in range(1, 7))
    for y in (
        vibrato,
        fixture(4.6, harmonic=False).mean(axis=1),
        fixture(0).mean(axis=1),
        fixture(26).mean(axis=1),
    ):
        assert len(recover(hits, PAIR, np.pad(y, (SR, SR)), 440)) == 3
