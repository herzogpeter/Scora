"""Isolated, generated acoustic probes for the orchestra decoder."""

import numpy as np
import pytest

from server import orchestral
from server.keyboard import SR
from server.profiles import tracks


def decode(probes, ids=None, tuning=440, stereo=False):
    y = np.zeros((SR, 2), np.float32)
    probs = np.zeros((100, 88), np.float32)
    onsets = np.zeros_like(probs)
    for pitch, harmonics, decay, start, stop, pan in probes:
        a, b = round(start * SR), round(stop * SR)
        t = np.arange(b - a) / SR
        f = tuning * 2 ** ((pitch - 69) / 12)
        x = sum(gain * np.sin(2 * np.pi * f * h * t) for h, gain in harmonics.items())
        y[a:b] += 0.07 * (x * np.exp(-decay * t))[:, None] * np.array([1 - pan, 1 + pan])
        probs[round(start * 100) : round(stop * 100), pitch - 21] = 0.9
        onsets[round(start * 100), pitch - 21] = 0.85
    parts = [p for p in tracks("orchestra") if ids is None or p.id in ids.split()]
    return orchestral.detect(
        (probs, onsets, 0.01), y.mean(axis=1), tuning, parts, y if stereo else None
    )


@pytest.mark.parametrize(
    "pitch,harmonics,decay,ids,expected",
    [
        (79, {1: 1, 2: 0.11}, 0, None, "fl"),
        (66, {1: 1, 3: 0.43, 5: 0.18}, 0, None, "cl"),
        (68, {1: 1, 2: 1, 3: 0.8, 4: 0.6}, 0, None, "tp"),
        (45, {1: 1, 1.5: 0.55, 2: 0.1}, 4, None, "timp"),
        (37, {1: 1, 2: 0.63, 3: 0.23}, 0, "db tuba", "db"),
        (76, {1: 1, 2: 0.5, 3: 0.24}, 0, "vn1 vn2", "vn1"),
        (60, {1: 1, 2: 0.4}, 5, None, "hp"),
    ],
)
def test_timbre_priors(pitch, harmonics, decay, ids, expected):
    result = decode([(pitch, harmonics, decay, 0, 1, 0)], ids, tuning=415)
    assert [(h.track, h.pitch) for h in result] == [(expected, pitch)]
    assert 0 < result[0].confidence < 1


def test_harp_retains_independent_decays():
    result = decode(
        [(p, {1: 1, 2: 0.38}, 6, 0, end, 0) for p, end in [(54, 0.66), (62, 0.87), (71, 1)]],
        "hp vn1 fl vc",
    )
    assert [(h.pitch, h.track) for h in result] == [(54, "hp"), (62, "hp"), (71, "hp")]
    assert len({h.end for h in result}) == 3


def test_subset_range_reservation_and_ambiguity():
    events = [(71, {1: 1, 2: 0.6, 3: 0.2}, 0, 0, 1, 0)]
    assert not decode(events, "")
    assert not decode(events, "db")
    only = decode(events, "vn1")
    ambiguous = decode(events, "vn1 vn2")
    assert len(ambiguous) == 1
    assert ambiguous[0].confidence < only[0].confidence
    reserved = decode(events + [(76, {1: 1}, 0, 0.48, 1, 0)], "vn1")
    assert [h.pitch for h in reserved] == [71]


def test_stereo_continuity_through_crossing():
    probes = [
        (p, {1: 1, 2: 0.6, 3: 0.2}, 0, a, a + 0.5, pan)
        for p, a, pan in [(77, 0, 0.85), (66, 0, -0.85), (67, 0.5, 0.85), (75, 0.5, -0.85)]
    ]
    result = decode(probes, "vn1 vn2", stereo=True)
    assert [h.pitch for h in result if h.track == "vn1"] == [77, 67]
    assert [h.pitch for h in result if h.track == "vn2"] == [66, 75]


def test_silence_has_no_synthetic_doublings():
    assert decode([]) == []
