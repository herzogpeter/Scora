from copy import deepcopy

import numpy as np
import pytest

from server.audio import SR
from server.ensemble import Measure
from server.notation_time import refine
from server.performance import Hit
from server.profiles import tracks


def tone(hz=440, end=0.75, decay=0):
    t = np.arange(2 * SR) / SR
    return np.where(
        (t > 0.125) & (t < end), 0.15 * np.sin(2 * np.pi * hz * t) * np.exp(-decay * t), 0
    ).astype(np.float32)


def written(hits, y, profile="orchestra", tuning=440):
    return refine(hits, [Measure()], tracks(profile), profile, y, tuning, 4)


@pytest.mark.parametrize("end", [0.645, 0.84])
def test_sounding_release_recovered_in_mix(end):
    original = Hit(0.125, end, 69, "fl", 0.85, alternatives=[dict(track="ob", support=0.1)])
    copy = deepcopy(original)
    (note,) = written([original], tone(415) + tone(550, 1.3), tuning=415)
    assert note.end == pytest.approx(0.75, abs=0.035)
    assert note.start == original.start
    assert note.alternatives == original.alternatives
    note.alternatives[0]["track"] = "cl"
    assert original == copy


def test_respect_existing_timing_and_technique():
    y = tone()
    for end, technique in [(0.748, ""), (0.84, "staccato"), (0.84, "possible unison")]:
        h = Hit(0.125, end, 69, "fl", 0.85, technique=technique)
        assert written([h], y) == [h]
    h = Hit(0.125, 0.84, 69, "fl", 0.85)
    for y in [np.zeros(SR), tone(550), tone(440, 1.3)]:
        assert written([h], y) == [h]


def test_keep_true_repeats_and_merge_continuous_piano_note():
    hits = [Hit(0.125, 0.5, 69, "rh", 0.75), Hit(0.5, 0.88, 69, "rh", 0.7)]
    y = tone(end=0.875, decay=1.2)
    (merged,) = written(hits, y, "piano")
    assert merged.start == 0.125 and merged.end == 0.88
    assert hits[0].end == 0.5
    y[round(SR * 0.465) : round(SR * 0.5)] = 0
    assert written(hits, y, "piano") == hits


def test_piano_decay_before_damping():
    h = Hit(0.125, 0.645, 69, "rh", 0.75)
    (note,) = written([h], tone(decay=2.2), "piano")
    assert note.end == pytest.approx(0.75, abs=0.035)
