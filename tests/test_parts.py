"""Independent pitch tracks, including ambiguous crossings and unisons."""

import numpy as np
import pytest

from server.parts import violins


def duet(lines):
    inst = np.zeros((len(lines), 88))
    pan = np.zeros_like(inst)
    for k, (a, b) in enumerate(lines):
        for pitch, balance in [(a, -0.65), (b, 0.65)]:
            if pitch:
                inst[k, pitch - 21] = 0.8
                pan[k, pitch - 21] = balance if a != b else 0
    return inst, pan, [[None, None, None, 45] for _ in lines]


@pytest.mark.parametrize(
    "lines",
    [
        [(74, 64), (72, 66), (70, 68), (68, 70), (66, 72)],
        [(74, 66), (72, 68), (70, 70), (68, 72), (66, 74)],
        [(74, 66), (74, None), (74, None), (None, None), (71, 65)],
    ],
)
def test_mono_motion_and_rests(lines):
    inst, _, outer = duet(lines)
    assert violins(inst, None, None, outer) == lines


def test_stereo_resolves_ambiguous_stationary_pitches():
    lines = [(71, 69), (71, 69), (69, 71), (69, 71)]
    inst, pan, outer = duet(lines)
    assert violins(inst, None, None, outer) == [(71, 69)] * 4
    assert violins(inst, None, None, outer, pan=pan) == lines


def test_doubling_needs_separate_ensemble_support():
    lines = [(74, 65)] * 5
    inst, _, outer = duet(lines)
    voice = np.zeros_like(inst)
    voice[:, 74 - 21] = 0.86
    for row in outer:
        row[0] = 74
    evidence = inst.copy()
    evidence[:, 74 - 21] = 0.02
    assert violins(inst, voice, evidence, outer) == [(None, 65)] * 5
    assert violins(inst, None, inst, outer) == [(None, 65)] * 5
    assert violins(inst, voice, inst, outer) == lines


def test_distractor_can_be_masked_and_inputs_are_unchanged():
    lines = [(72, 64)] * 5
    inst, _, outer = duet(lines)
    inst[:, 77 - 21] = 0.95
    original = inst.copy()
    other = np.zeros_like(inst)
    other[:, 77 - 21] = 0.95
    assert violins(inst, None, None, outer, other=other) == lines
    np.testing.assert_equal(inst, original)


def test_stereo_carries_identity_over_blended_unison():
    lines = [(74, 66), (72, 68), (70, 70), (72, 68), (74, 66)]
    inst, pan, outer = duet(lines)
    assert violins(inst, None, None, outer, pan=pan) == lines


def test_vocal_bleed_cannot_displace_two_clear_strings_in_mono():
    lines = [(70, 64)] * 4
    inst, _, outer = duet(lines)
    voice = np.zeros_like(inst)
    inst[:, 74 - 21] = 0.96
    voice[:, 74 - 21] = 0.92
    for row in outer:
        row[0] = 74
    assert violins(inst, voice, inst, outer) == lines
