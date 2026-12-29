"""Assignment probes separate the acoustic detector from the part decoder."""

import numpy as np
import pytest

from server import audio, lines
from server.ensemble import Track
from server.performance import Hit
from server.profiles import tracks

SR = audio.SR


def hit(pitch, start=0, end=0.5):
    return Hit(start, end, pitch, "", 0.85)


def render(notes):
    """Original test tones. Each tuple supplies pitch, attack, release, pan, decay."""
    x = np.zeros((SR, 2), dtype=np.float32)
    for p, a, b, pan, decay in notes:
        start, end = round(SR * a), round(SR * b)
        t = np.arange(end - start) / SR
        f = 440 * 2 ** ((p - 69) / 12)
        tone = sum(0.08 * np.sin(2 * np.pi * t * h * f) / h**1.4 for h in range(1, 6)) * np.exp(
            -t * decay
        )
        x[start:end, 0] += tone * (1 - pan)
        x[start:end, 1] += tone * (1 + pan)
    return x.mean(axis=1), x


@pytest.mark.parametrize(
    "profile,pitches,ids",
    [
        ("chamber", [43, 55, 64, 72], ["vc", "va", "vn2", "vn1"]),
        ("satb", [45, 53, 60, 69], ["b", "t", "a", "s"]),
        ("renaissance", [43, 50, 59, 67], ["b", "t", "a", "s"]),
    ],
)
def test_lines_assign_only_observed_pitches(profile, pitches, ids, monkeypatch):
    events = [hit(n) for n in pitches]
    monkeypatch.setattr(lines.keyboard, "candidates", lambda *_: events)
    y, x = render([(n, 0, 0.5, 0, 0.25) for n in pitches])
    assigned = lines.detect(None, y, 440, profile, x)
    assert [(h.track, h.pitch) for h in assigned] == list(zip(ids, pitches))
    assert all(0 < h.confidence <= 0.85 for h in assigned)
    assert all(h.track == "" for h in events)


def test_color_continuity_tracks_stereo_crossing():
    # The upper line moves below the lower line. Stereo cues continue
    # across the change in register without imposing a seating convention.
    notes = [
        (72, 0, 0.5, -0.85, 0.2),
        (67, 0, 0.5, 0.85, 0.2),
        (66, 0.5, 1, -0.85, 0.2),
        (71, 0.5, 1, 0.85, 0.2),
    ]
    y, x = render(notes)
    source = [hit(p, a, b) for p, a, b, *_ in notes]
    for stereo in (x, x[:, ::-1]):
        result = lines.assign(source, tracks("chamber")[:2], y, 440, stereo)
        assert [n.pitch for n in result if n.track == "vn1"] == [72, 66]
        assert [n.pitch for n in result if n.track == "vn2"] == [67, 71]


def test_hold_reservation_range_and_no_unison_fabrication():
    y = np.zeros(SR)
    source = [hit(78, 0, 0.95), hit(75, 0.5, 0.9), hit(32), hit(94)]
    result = lines.assign(source, tracks("satb"), y, 440)
    assert [(n.pitch, n.track) for n in result] == [(78, "s"), (75, "a")]
    assert result[0].end == 0.95
    assert len(lines.assign([hit(60)], tracks("satb"), y, 440)) == 1


def test_joint_choice_and_confidence_are_not_greedy():
    y = np.zeros(SR)
    choices = [Track(id="a", name="A", low=60, high=80), Track(id="b", name="B", low=60, high=72)]
    ambiguous = lines.assign([hit(68)], choices, y, 440, centers={"a": 68, "b": 68}, ordered=False)
    constrained = lines.assign([hit(68), hit(75)], choices, y, 440, ordered=False)
    assert [n.track for n in constrained] == ["b", "a"]
    assert constrained[0].confidence > ambiguous[0].confidence


def test_romantic_sustain_and_hand_split(monkeypatch):
    notes = [(43, 0, 1, 0, 4), (60, 0, 1, 0, 4), (74, 0, 1, 0, 0.15)]
    y, x = render(notes)
    monkeypatch.setattr(lines.keyboard, "candidates", lambda *_: [hit(p, 0, 1) for p, *_ in notes])
    result = lines.detect(None, y, 440, "romantic", x)
    assert [(n.pitch, n.track) for n in result] == [(43, "lh"), (60, "rh"), (74, "vn1")]


def test_actual_model_quartet():
    y, x = render([(p, 0, 1, pan, 0.25) for p, pan in zip((43, 55, 64, 72), (-0.8, -0.3, 0.3, 0.8))])
    frames = audio.predict(y, 440, lambda *_: None, 0, 100)
    result = lines.detect(frames, y, 440, "chamber", x)
    assert {(n.pitch, n.track) for n in result} == {(43, "vc"), (55, "va"), (64, "vn2"), (72, "vn1")}


def test_vocal_split_needs_amplitude_evidence():
    from server.legato import smooth

    voice, _ = render([(69, 0, 1, 0, 0)])
    estimates = [hit(69), hit(69, 0.5, 1)]
    assert len(smooth(estimates, voice, 440)) == 1
    voice[int(0.48 * SR) : int(0.52 * SR)] = 0
    assert len(smooth(estimates, voice, 440)) == 2
