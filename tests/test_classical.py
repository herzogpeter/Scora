"""Acoustic articulation and phrase continuity, independent of the pitch model."""

import numpy as np
import pytest

from server import classical, lines
from server.audio import SR
from server.performance import Hit


def test_fresh_attack_preserved_and_uninterrupted_pitch_joined():
    y = np.sin(2 * np.pi * 440 * np.arange(SR) / SR)
    hits = [Hit(0, 0.5, 69, "", 0.9), Hit(0.5, 1, 69, "", 0.8)]
    joined = classical.articulations(hits, y, 440)
    assert [(h.start, h.end) for h in joined] == [(0, 1)]
    assert hits[0].end == 0.5
    y[round(0.47 * SR) : round(0.5 * SR)] = 0
    assert len(classical.articulations(hits, y, 440)) == 2


def test_quiet_evidenced_leadin_survives_while_silent_ghost_does_not():
    y = np.sin(2 * np.pi * 440 * np.arange(SR) / SR)
    hits = [Hit(0, 0.1, 69, "", 0.35), Hit(0.1, 1, 69, "", 0.9)]
    y[: round(0.1 * SR)] *= 0.01
    assert classical.articulations(hits, y, 440)[0].start == 0
    y[: round(0.1 * SR)] = 0
    assert classical.articulations(hits, y, 440)[0].start == 0.1


@pytest.mark.parametrize("profile", ["satb", "renaissance"])
def test_delayed_high_entry_leaves_alto_held(monkeypatch, profile):
    hits = [Hit(0, 1, 71, "", 0.9), Hit(0.2, 0.9, 81, "", 0.9)]
    monkeypatch.setattr(lines.keyboard, "candidates", lambda *_: hits)
    out = lines.detect(None, np.zeros(SR), 440, profile)
    assert [(h.track, h.end) for h in out] == [("a", 1), ("s", 0.9)]
    assert all(h.track == "" for h in hits)


def test_ambiguous_attack_joins_solo_phrase_only_when_supported(monkeypatch):
    def color(h, *_):
        return lines.Color(0.6, 0.1, 0.68 if h.pitch == 68 else 1.0)

    monkeypatch.setattr(lines, "features", color)
    hits = [Hit(0, 0.3, 68, "", 0.9), Hit(0.3, 0.6, 70, "", 0.9)]
    assert classical.melody(hits[:1], None, 440, None)[0].track != "vn1"
    assert [h.track for h in classical.melody(hits, None, 440, None)] == ["vn1", "vn1"]
    hits[1].start = 1
    hits[1].end = 1.3
    assert classical.melody(hits, None, 440, None)[0].track != "vn1"


def test_quartet_crossing_over_held_inner_and_bass_lines(monkeypatch):
    hits = [
        Hit(0, 0.5, 72, "", 0.9),
        Hit(0, 0.5, 67, "", 0.9),
        Hit(0.5, 1, 66, "", 0.9),
        Hit(0.5, 1, 71, "", 0.9),
        Hit(0, 1, 58, "", 0.9),
        Hit(0, 1, 41, "", 0.9),
    ]
    monkeypatch.setattr(lines.keyboard, "candidates", lambda *_: hits)
    for direction in (-1, 1):

        def color(h, *_):
            pan = {72: -0.85, 66: -0.85, 67: 0.85, 71: 0.85}.get(h.pitch, 0.0)
            return lines.Color(direction * pan, 0.3, 0.8)

        monkeypatch.setattr(lines, "features", color)
        out = lines.detect(None, np.zeros(SR), 440, "chamber")
        assert [h.pitch for h in out if h.track == "vn1"] == [72, 66]
        assert [h.pitch for h in out if h.track == "vn2"] == [67, 71]
