"""Acoustic unit probes and an actual Basic Pitch integration test."""

import numpy as np
import pytest

from server.audio import predict
from server.keyboard import SR, candidates, detect, hands
from server.performance import Hit
from server.tracking import Frames


def signal(events, tuning=440):
    p = np.zeros((100, 88))
    o = np.zeros_like(p)
    y = np.zeros(SR, dtype=np.float32)
    for pitch, a, b in events:
        p[a:b, pitch - 21] = 0.72
        o[a, pitch - 21] = 0.93
        lo = round(SR * a / 100)
        hi = round(SR * b / 100)
        t = np.arange(hi - lo) / SR
        f = tuning * 2 ** ((pitch - 69) / 12)
        y[lo:hi] += 0.15 * np.sin(2 * np.pi * f * t) * np.exp(-2 * t)
    return y, Frames(p, o, 0.01, y, tuning, SR)


def test_ringing_chord_and_hand_separation():
    y, frames = signal([(40, 5, 93), (60, 5, 77), (64, 5, 61), (67, 5, 40)])
    hits = detect(frames, y, 440, "piano")
    assert [(h.track, h.pitch) for h in hits] == [("lh", 40), ("rh", 60), ("rh", 64), ("rh", 67)]
    assert [round(h.end, 2) for h in hits] == [0.93, 0.77, 0.61, 0.40]
    assert all(0 < h.confidence < 1 and 1 <= h.velocity <= 127 for h in hits)


def test_silent_recording_never_generates_notes_from_model_padding():
    _, frames = signal([(60, 0, 90)])
    for mode in ("piano", "solo"):
        assert detect(frames, np.zeros(SR), 440, mode) == []


def test_one_repeated_pitch_without_padding_artifacts():
    y, frames = signal([(60, 0, 50), (60, 50, 100)])
    frames[0][25, 39] = 0
    hits = candidates(frames, y, 440)
    assert [(h.start, h.end) for h in hits] == [(0, 0.50), (0.50, 1)]
    assert all(h.track == "" for h in hits)


def test_weak_overtone_suppressed_only_with_direct_evidence():
    y, frames = signal([(60, 10, 90)])
    frames[0][10:90, 51] = 0.39
    frames[1][10, 51] = 0.55
    t = np.arange(SR) / SR
    partial = np.sin(2 * np.pi * 440 * 2 ** (3 / 12) * t)
    assert [h.pitch for h in candidates(frames, y + 0.025 * partial, 440)] == [60]
    assert [h.pitch for h in candidates(frames, y + 0.15 * partial, 440)] == [60, 72]


def test_solo_prefers_f0_and_is_monophonic():
    y, frames = signal([(69, 5, 50), (72, 53, 90)], 415)
    frames[0][10:43, 60] = 0.89
    hits = detect(frames, y, 415, "solo")
    assert [(h.track, h.pitch) for h in hits] == [("solo", 69), ("solo", 72)]
    assert hits[0].end <= hits[1].start


def test_pedal_is_a_clue_and_does_not_extend_written_durations():
    notes = [Hit(0, 1, p, "", 0.9) for p in (40, 60, 64)] + [
        Hit(0.6, 1.5, p, "", 0.8) for p in (43, 67)
    ]
    hits = hands(notes)
    assert sum(h.technique == "possible pedal" for h in hits) == 1
    assert [h.end for h in hits] == [1, 1, 1, 1.5, 1.5]
    assert all(not n.technique for n in notes)


def test_actual_model_repeated_tone():
    y, _ = signal([(69, 10, 45), (69, 51, 92)])
    frames = predict(y, 440, lambda *_: None, 0, 100)
    for mode in ("solo", "piano"):
        hits = detect(frames, y, 440, mode)
        assert [h.pitch for h in hits] == [69, 69]
        assert [h.start for h in hits] == pytest.approx([0.1, 0.51], abs=0.035)
        assert [h.end for h in hits] == pytest.approx([0.45, 0.92], abs=0.035)
