import pytest
from fastapi.testclient import TestClient

from analysis.accuracy.genre_cases import CLOCK, PROBES, fixture
from server import recognition
from server.ensemble_export import xml_bytes
from server.main import app


def test_roster_has_stable_expanded_parts_and_extras():
    parts = recognition.instrumentation("orchestra", ["cl_2", "lead", "cl", "kit", "cl_3"])
    assert [t.id for t in parts] == ["cl", "cl_2", "cl_3", "lead", "kit"]
    assert parts[1].transpose == parts[0].transpose == -2
    assert parts[1].name != parts[0].name
    for bad in (["cl_2"], ["cl", "cl_5"], ["fl", "../cl"], ["kit", "kit_2"]):
        with pytest.raises(ValueError):
            recognition.instrumentation("orchestra", bad)
    assert len(recognition.instrumentation("orchestra")) == 15
    extras = TestClient(app).get("/api/ensemble/decoders").json()["extras"]
    assert [t["id"] for t in extras] == ["lead", "kit"]


def test_percussion_is_not_sent_through_pitch_recognition():
    y, _ = fixture(PROBES["rock"])
    for isolated in (None, lambda _: y):
        score = recognition.decode(y, "orchestra", parts=["kit"], isolated=isolated, **CLOCK)
        hits = [n for b in score.bars for n in b.notes]
        assert hits and all(n.track == "kit" and n.pitch in (36, 38, 42) for n in hits)
        assert b"<unpitched>" in xml_bytes(score)


def test_desks_preserve_distinct_channels_and_possible_unisons():
    y, _ = fixture(PROBES["solo"])
    score = recognition.decode(y, "orchestra", parts=["fl", "fl_2"], isolated=lambda _: y, **CLOCK)
    assert {n.track for b in score.bars for n in b.notes} == {"fl", "fl_2"}
    assert xml_bytes(score).count(b"<score-part ") == 2
