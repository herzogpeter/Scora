from copy import deepcopy
from dataclasses import replace

import numpy as np
import pytest

from server.audio import SR
from server.fusion import reconcile
from server.performance import Hit
from server.profiles import tracks

PARTS = tracks("orchestra")


def signal(hz=440, start=0.15, end=0.85):
    y = np.zeros(SR, np.float32)
    window = y[round(start * SR) : round(end * SR)]
    window[:] = 0.14 * np.sin(2 * np.pi * hz * np.arange(len(window)) / SR)
    return y


def test_agreement_adjusts_edges_without_changing_originals():
    source = Hit(0.1, 0.9, 69, "fl", 0.74)
    mask = Hit(0.15, 0.85, 69, "fl", 0.81)
    all_inputs = [source, mask]
    original = deepcopy(all_inputs)
    notes = reconcile([source], [mask], signal(), 440, PARTS)
    assert len(notes) == 1
    h = notes[0]
    assert source.start < h.start <= mask.start
    assert source.end > h.end >= mask.end
    assert source.confidence < h.confidence < 0.8
    assert original == all_inputs
    flat = reconcile([source], [mask], signal(440, 0, 1), 440, PARTS)
    assert flat[0].start == source.start and flat[0].end == source.end


def test_supported_doubling_preserved_and_leakage_does_not_create_unisons():
    source = Hit(0.15, 0.85, 69, "fl", 0.81)
    extra = replace(source, track="ob", technique="possible unison", confidence=0.34)
    leakage = replace(source, track="cl", confidence=0.7)
    result = reconcile([source, extra], [leakage] * 5, signal(), 440, PARTS)
    assert {h.track for h in result} == {"fl", "ob"} and len(result) == 2
    assert source.alternatives == []
    assert sum(len(h.alternatives) for h in result) == 1
    assert reconcile([source], [extra], signal(), 440, PARTS) == [source]


def test_novel_event_requires_a_stable_peak_in_mix():
    candidate = Hit(0.15, 0.85, 69, "fl", 0.81)
    for y in [
        np.zeros(SR),
        signal(493.88),
        signal(440, 0.15, 0.183),
        np.random.default_rng(4).normal(size=SR),
    ]:
        assert not reconcile([], [candidate], y, 440, PARTS)
    result = reconcile(
        [], [candidate, replace(candidate, track="ob", confidence=0.67)], signal(415), 415, PARTS
    )
    assert len(result) == 1 and result[0].track == "fl" and result[0].confidence < 0.65


@pytest.mark.parametrize("track,pitch", [("vn1", 69), ("fl", 40), ("missing", 69)])
def test_unavailable_staff(track, pitch):
    source = Hit(0.12, 0.9, 67, "vn1", 0.8)
    mask = Hit(0.15, 0.85, pitch, track, 0.86)
    assert reconcile([source], [mask], signal(), 440, PARTS) == [source]


def test_reject_same_pitch_fragments_and_harmonic_leakage():
    source = Hit(0.1, 0.9, 57, "vc", 0.7)
    fragments = [replace(source, start=0.4, end=0.84), Hit(0.12, 0.84, 69, "fl", 0.89)]
    assert reconcile([source], fragments, signal(220) + signal(), 440, PARTS) == [source]


def test_neighboring_repeated_attacks_are_independent():
    a = Hit(0.12, 0.42, 69, "vn1", 0.73)
    b = replace(a, start=0.50, end=0.85)
    y = signal(440, 0.12, 0.42) + signal(440, 0.5, 0.85)
    notes = reconcile([a], [b], y, 440, PARTS)
    assert len(notes) == 2 and notes[0] == a and notes[1].start == 0.5
