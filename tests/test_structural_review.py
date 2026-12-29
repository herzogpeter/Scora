"""No external model calls. The API stages only proposals validated against the submitted draft."""

import json

import pytest
from fastapi.testclient import TestClient

from server import main, ultra
from server.codex import ReviewError
from server.music import Note
from server.study import study


def request(audio=True):
    return ultra.ReviewRequest(project=study(), index=0, last=1, audio=audio)


def note(pitch, duration=4, shift=0, tie=False):
    return dict(pitch=pitch, duration=duration, shift=shift, tie=tie)


def line(part, *notes):
    return dict(part=part, notes=list(notes))


def suggestion(*lines, tick=0, duration=8, bar=1):
    return dict(
        bar=bar,
        rule="figures",
        advice="Check this attack.",
        tick=tick,
        pitch=None,
        part=None,
        figure=None,
        edit=dict(duration=duration, lines=list(lines)) if lines else None,
    )


def review(*items):
    return dict(summary="Check this passage.", suggestions=list(items))


def accept(req, *items):
    return ultra.stage(req, ultra.Review.model_validate(review(*items)), list(range(len(items))))


SPLIT = suggestion(line(2, note("F4"), note("G4", shift=-0.2)))
FIGURE = suggestion() | dict(figure="6")
PITCH = suggestion() | dict(pitch="C5", part=1)


def test_staging_subset_and_provenance_without_mutation():
    req = request()
    original = req.project.model_dump_json()
    response = ultra.validate_review(json.dumps(review(SPLIT, FIGURE, PITCH)), req)
    p = ultra.stage(req, response, [2, 0])
    a, b = p.bars[0].parts[2][:2]
    assert a.p == "F4" and b.p == "G4" and b.shift == -0.2
    assert all(n.ai_edited and n.locked and n.confidence is None for n in (a, b, p.bars[0].parts[1][0]))
    assert p.bars[0].figures[0] == "5/3"
    assert req.project.model_dump_json() == original
    p = ultra.stage(req, response, [1])
    assert p.bars[0].figures[0] == "6" and p.bars[0].figures_edited and p.bars[0].ai_figures
    for indices in ([], [-1], [True], [3], [0, 0]):
        with pytest.raises(ReviewError):
            ultra.stage(req, response, indices)


def test_join_same_pitch_and_keep_independent_reattack():
    req = request()
    p = accept(req, suggestion(line(2, note("E4", 8)), tick=8))
    assert p.bars[0].parts[2][-1].d == 8
    p = accept(req, suggestion(line(2, note("F4", 4, tie=True), note("F4"))))
    assert p.bars[0].parts[2][0].tie


def test_insert_and_two_staff_move_with_pin():
    req = request()
    req.project.bars[0].parts[1][0].p = "R"
    p = accept(req, suggestion(line(1, note("A4", 2)), duration=2))
    assert p.bars[0].parts[1][0].p == "A4"
    p = accept(
        req,
        suggestion(
            line(1, note("F4", 8)), line(2, note("R", 2), note("Bb4", 2), note("C5", 2), note("Bb4", 2))
        ),
    )
    assert p.bars[0].parts[1][0].p == "F4" and p.bars[0].parts[2][0].locked


def test_reindex_existing_slurs_and_preserve_syllable():
    req = request()
    req.project.bars[0].parts[0][1].lyric = "private"
    p = accept(req, suggestion(line(0, note("D5", 4), note("E5", 2)), duration=6))
    assert p.bars[0].slurs == [(0, 0, 2), (0, 3, 5)]
    assert p.bars[0].parts[0][2].lyric == "private"


def test_conditional_tie_across_bars_must_survive_selected_subset():
    req = request()
    link = suggestion(line(2, note("E4", 4, tie=True)), tick=12, duration=4)
    pitch = suggestion(bar=2) | dict(pitch="E4", part=2)
    response = ultra.validate_review(json.dumps(review(link, pitch)), req)
    with pytest.raises(ReviewError):
        ultra.stage(req, response, [0])
    assert ultra.stage(req, response, [0, 1]).bars[0].parts[2][-1].tie
    req.last = 0
    with pytest.raises(ReviewError):
        accept(req, suggestion(line(2, note("F4", 4, tie=True)), tick=12, duration=4))


@pytest.mark.parametrize("attr,value", [("lyric", "à"), ("ornament", "turn"), ("locked", True)])
def test_protected_notes(attr, value):
    req = request()
    setattr(req.project.bars[0].parts[2][0], attr, value)
    with pytest.raises(ReviewError):
        accept(req, SPLIT)


@pytest.mark.parametrize(
    "items",
    [
        [SPLIT, SPLIT],
        [SPLIT, suggestion() | dict(part=2, pitch="A4")],
        [SPLIT | dict(part=2, pitch="A4")],
        [suggestion(line(2, note("F4", 8)))],
        [suggestion(line(2, note("F4", 4)))],
        [suggestion(line(2, note("F4", 8, shift=0.2)))],
        [suggestion(line(2, note("F4", 4, tie=True), note("D4", 4)))],
        [suggestion(line(2, note("F4", 4, tie=True), note("R", 4)))],
        [suggestion(line(2, note("R", 8)), tick=10)],
        [suggestion(line(3, note("R", 8)))],
        [suggestion(line(2, note("C4", 5), note("R", 3)))],
        [suggestion(line(2, note("A4", 8)), line(2, note("C4", 8)))],
        [suggestion(line(0, note("A4", 8)))],
    ],
)
def test_reject_overlaps_or_destructive_changes(items):
    with pytest.raises(ReviewError):
        ultra.validate_review(json.dumps(review(*items)), request())


def test_reject_pickup_and_require_audio_on_server():
    req = request(False)
    with pytest.raises(ReviewError):
        accept(req, SPLIT)
    req.audio = True
    req.project.bars[0].pickup = 8
    req.project.bars[0].parts[2][0] = Note(p="R", d=8)
    for s in (SPLIT, FIGURE, PITCH):
        with pytest.raises(ReviewError):
            accept(req, s)


def test_strict_schema_and_scoped_context(tmp_path, monkeypatch):
    req = request()
    req.project.bars[0].parts[0][0].lyric = "private"
    monkeypatch.setattr(ultra, "contextual", lambda payload, folder: {"ok": folder == tmp_path})
    text = ultra.context(req, tmp_path)
    data = json.loads(text)
    assert data["support"]["ok"] and "private" not in text
    assert {"tie", "triplet", "confidence", "pinned", "has_lyric"} <= data["bars"][0]["parts"][0][
        0
    ].keys()
    schema = ultra.output_schema()
    for obj in [schema, *schema["$defs"].values()]:
        assert not obj["additionalProperties"] and set(obj["properties"]) == set(obj["required"])


def test_local_stage_route():
    client = TestClient(main.app)
    body = dict(payload=request().model_dump(), review=review(SPLIT), selected=[0])
    ok = client.post("/api/ultra/stage", json=body)
    assert ok.status_code == 200 and ok.json()["bars"][0]["parts"][2][1]["p"] == "G4"
    body["payload"]["audio"] = False
    assert client.post("/api/ultra/stage", json=body).status_code == 422
