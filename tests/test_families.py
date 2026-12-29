"""Single-mix diagnostics. No source tracks or performance files are needed."""

import numpy as np
import pytest

from server.audio import SR
from server.families import family, separate
from server.performance import Hit
from server.profiles import INSTRUMENTS, tracks


def signals(seconds=5):
    times = np.arange(round(SR * seconds)) / SR
    x = 0.25 * np.sin(2 * np.pi * 440 * times)
    y = 0.24 * np.sin(2 * np.pi * 440 * 2 ** (5 / 12) * times + 0.6)
    stereo = np.column_stack([x + 0.2 * y, 0.2 * x + y]).astype(np.float32)
    events = [Hit(0, seconds, 69, "vn1", 0.85), Hit(0, seconds, 74, "fl", 0.81)]
    return stereo.mean(axis=1), stereo, events, x, y


def test_mapping_and_automatic_family_separation():
    assert family(INSTRUMENTS["lead"]) == "voices"
    assert family(INSTRUMENTS["db"]) == "strings"
    assert family(INSTRUMENTS["hp"]) == family(INSTRUMENTS["timp"]) == "percussion"
    mix, stereo, events, x, y = signals()
    original = mix.copy()
    split = separate(mix, stereo, events, tracks("orchestra"), 440)
    assert set(split) == {"woodwinds", "brass", "strings", "percussion", "residual"}
    assert all(a.dtype == np.float32 and a.shape == mix.shape for a in split.values())
    assert np.array_equal(mix, original)
    assert np.allclose(sum(split.values()), mix, atol=2e-7)
    for source, target, other in [(split["strings"], x, y), (split["woodwinds"], y, x)]:
        assert np.corrcoef(source, target)[0, 1] > 0.95
        assert abs(np.corrcoef(source, other)[0, 1]) < 0.1
    assert not split["percussion"].any()
    assert not split["brass"].any()


def test_dual_mono_preserves_mono_and_accepts_gains():
    mix, _, events, _, _ = signals(1)
    parts = [INSTRUMENTS["vn1"], INSTRUMENTS["ob"]]
    a = separate(mix, None, events, parts, 440)
    b = separate(mix, np.column_stack((mix, mix)), events, parts, 440)
    assert all(np.array_equal(a[k], b[k]) for k in a)
    assert np.allclose(sum(a.values()), mix, atol=2e-7)
    assert not a["woodwinds"].any()
    events[0].alternatives = [dict(track="ob", support=0.8)]
    events[0].confidence = 0.26
    disputed = separate(mix, None, events, parts, 440)
    assert 0 < np.std(disputed["woodwinds"]) < np.std(disputed["strings"])
    assert np.allclose(sum(disputed.values()), mix, atol=2e-7)


@pytest.mark.parametrize("length", [0, 1, 77, 2000, 4096, 8193])
def test_unassigned_and_short_inputs(length):
    y = np.random.default_rng(112).normal(0, 0.1, length).astype(np.float32)
    result = separate(y, None, [], tracks("orchestra"), 440)
    assert np.array_equal(result["residual"], y)
    hit = Hit(0, length / SR, 43, "timp", 0.7)
    short = separate(y, None, [hit], [INSTRUMENTS["timp"]], 440)
    assert all(np.isfinite(a).all() for a in short.values())
    assert np.allclose(sum(short.values()), y, atol=1e-7)


def test_overlap_add_independent_of_batch_size(monkeypatch):
    from server import families

    y, stereo, events, _, _ = signals()
    events.extend([Hit(2.93, 3.08, 51, "timp", 0.7), Hit(3.02, 3.92, 66, "tp", 0.5)])
    first = separate(y, stereo, events, tracks("orchestra"), 440)
    monkeypatch.setattr(families, "_BATCH", 5)
    second = separate(y, stereo, events[::-1], tracks("orchestra"), 440)
    for name in first:
        assert np.allclose(first[name], second[name], atol=1e-7)


def test_stereo_position_discounts_unrelated_overtone():
    t = np.arange(SR) / SR
    primary = 0.4 * np.sin(2 * np.pi * 440 * t)
    overlap = 0.35 * np.sin(2 * np.pi * 880 * t)
    stereo = np.column_stack([primary + 0.04 * overlap, 0.04 * primary + overlap])
    mix = stereo.mean(axis=1)
    h = [Hit(0, 1, 69, "vn1", 0.9)]
    a = separate(mix, None, h, [INSTRUMENTS["vn1"]], 440)
    b = separate(mix, stereo, h, [INSTRUMENTS["vn1"]], 440)
    assert abs(b["strings"] @ overlap) < 0.75 * abs(a["strings"] @ overlap)
