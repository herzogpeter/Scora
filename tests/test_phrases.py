from copy import deepcopy

import numpy as np
import pytest

from server import lines, phrases
from server.ensemble import Track
from server.performance import Hit
from server.profiles import INSTRUMENTS

Y = np.zeros(100)
PARTS = [Track(id="one", name="One", low=40, high=80), Track(id="two", name="Two", low=40, high=80)]


def test_lookahead_can_reassign_an_ambiguous_entrance():
    # The early pitch fits both parts. A later simultaneous pitch has only one seat.
    tracks = [Track(id="a", name="A", low=50, high=80), Track(id="b", name="B", low=40, high=70)]
    early = Hit(0, 1.5, 64, "", 0.95)
    late = Hit(0.65, 1.4, 77, "", 0.96)
    assert phrases.assign([early], tracks, Y, 440)[0].track == "a"
    assert [(h.track, h.pitch) for h in phrases.assign([early, late], tracks, Y, 440)] == [
        ("b", 64),
        ("a", 77),
    ]


def test_prior_receives_original_candidates_and_preserves_alternatives():
    inputs = [
        Hit(j * 0.5, j * 0.5 + 0.55, sixty, "", 0.91, alternatives=[{"track": "one", "support": 0.75}])
        for j, sixty in enumerate([60, 61, 60, 62, 60, 59, 58, 59, 60, 59, 58, 60])
    ]
    before = deepcopy(inputs)
    originals = {id(h) for h in inputs}
    calls = []

    def prior(track, h, color):
        assert id(h) in originals
        calls.append((track.id, id(h)))
        return 0.78 if track.id == "two" else 0

    output = phrases.assign(inputs, PARTS, Y, 440, prior=prior)
    assert len(calls) == len(inputs) * len(PARTS)
    assert all(h.track == "one" and h.alternatives == inputs[0].alternatives for h in output)
    assert output[0].end == output[1].start
    output[0].alternatives[0]["support"] = 0
    assert inputs == before and len(output) == len(inputs)


def test_stereo_evidence_is_learned_for_either_seating(monkeypatch):
    parts = [INSTRUMENTS["vn1"], INSTRUMENTS["vn2"]]
    for orientation in (-1, 1):
        inputs = [
            Hit(start, start + 0.45, p, "", 0.95)
            for p, start in [(78, 0), (66, 0), (67, 0.5), (75, 0.5)]
        ]
        pan = {id(h): orientation * (1 if j % 2 else -1) for j, h in enumerate(inputs)}
        monkeypatch.setattr(lines, "features", lambda h, *_: lines.Color(pan[id(h)], 0.55, 0.8))
        assigned = phrases.assign(inputs, parts, Y, 440, centers={"vn1": 76, "vn2": 67})
        assert [h.pitch for h in assigned if h.track == "vn1"] == [78, 67]


def test_identical_clones_use_source_centers_and_mark_ambiguity():
    flute = INSTRUMENTS["fl"]
    twin = flute.model_copy(update=dict(id="fl_2"))
    notes = [Hit(0, 1, 64, "", 0.92)]

    def route(tracks):
        return phrases.assign(notes, tracks, Y, 440, centers={"fl": 64})

    a = route([flute])[0]
    b = route([twin, flute])
    assert len(b) == 1 and b[0].track == "fl_2" and b[0].confidence < a.confidence
    assert b[0].confidence == pytest.approx(0.92 * 0.49)


def test_unison_and_unsupported_hits():
    assert not phrases.assign([], PARTS, Y, 440)
    hits = [Hit(0, 0.09, 60, "", 0.97), Hit(0, 0.09, 60, "", 0.87), Hit(1, 2, 100, "", 0.8)]
    assert not phrases.assign(hits, [], Y, 440)
    assert len(phrases.assign(hits, PARTS[:1], Y, 440)) == 1
    assert {h.track for h in phrases.assign(hits, PARTS, Y, 440)} == {"one", "two"}
    assert not phrases.assign(hits, PARTS, Y, 440, prior=lambda *_: float("inf"))


def test_fragmented_repetition_is_not_a_melodic_trajectory():
    def line(pitches):
        return [Hit(i * 0.25, (i + 1) * 0.25, p, "vn1", 0.8) for i, p in enumerate(pitches)]

    assert not phrases.connected(line([60] * 10))
    assert phrases.connected(line([60, 61, 63, 62]))
