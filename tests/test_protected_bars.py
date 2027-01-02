"""Protection belongs to the measure, independently of each musician's note pins."""

import json

import numpy as np
import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from server import codex, ensemble_review, passage_review, regrid
from server.arrangement import Arrangement, arrange
from server.audio import SR
from server.ensemble import EnsembleNote, EnsembleScore, Measure, Symbol, Track
from server.reading import Reading, rewrite


@pytest.fixture
def score():
    def bar(i):
        note = EnsembleNote(track="a", pitch=60, confidence=0.2, start=0.2, duration=1)
        return Measure(start=i * 2, end=i * 2 + 2, notes=[note], protected=i == 0)

    return EnsembleScore(
        audio=True, captured=True, tracks=[Track(id="a", name="Flute")], bars=[bar(0), bar(1)]
    )


def test_protection_round_trips_without_changing_old_unprotected_documents(score):
    text = score.model_dump_json()
    assert EnsembleScore.model_validate_json(text) == score
    first, second = json.loads(text)["bars"]
    assert first["protected"] is True and "protected" not in second
    assert not Measure.model_validate(second).protected
    with pytest.raises(ValidationError):
        Measure.model_validate({**first, "protected": "false"})


def test_protected_bars_skip_automation_but_allow_manual_changes(score):
    first = score.bars[0]
    first.notes.append(EnsembleNote(track="a", pitch=61, start=2.2, duration=1, locked=True))
    first.chords.append(Symbol(start=0, symbol="Dm"))
    result = arrange(Arrangement(score=score, first=1, last=2, subdivision=1, infer=True))
    assert result.bars[0] == first and result.bars[1].notes[0].start == 0
    edited = arrange(Arrangement(score=result, first=1, last=1, section="Solo", chords=[]))
    assert edited.bars[0].protected and edited.bars[0].section == "Solo" and not edited.bars[0].chords
    edited.bars[0].protected = False
    unlocked = arrange(Arrangement(score=edited, first=1, last=1, subdivision=1))
    free, pinned = unlocked.bars[0].notes
    assert not free.locked and free.start == 0
    assert pinned.locked and pinned.start == 2.2


def test_local_and_single_bar_reviews_skip_protected_notes(score, tmp_path, monkeypatch):
    with pytest.raises(codex.ReviewError, match="protected"):
        ensemble_review.context(ensemble_review.Request(score=score, index=0))
    assert ensemble_review.context(ensemble_review.Request(score=score, index=1))["targets"]

    monkeypatch.setattr(passage_review.wavfile, "read", lambda *_a, **_kw: (SR, np.zeros(4 * SR, "i2")))
    monkeypatch.setattr(passage_review, "_pitch", lambda *_: 61)
    passage = passage_review.Passage(score=score, index=0, count=2)
    changes = [c for c in passage_review.proposals(passage, tmp_path) if c]
    assert [c["bar"] for c in changes] == [1]

    other = score.model_copy(deep=True)
    other.bars[0].notes[0].pitch = 61
    opinion = passage_review.Opinion(score=score, index=0, count=1, other=other)
    assert passage_review.compare(opinion)["targets"] == [dict(bar=0, id=score.bars[0].notes[0].id)]


def test_empty_protected_measure_blocks_lossy_whole_score_changes(score):
    score.bars[0].notes.clear()
    with pytest.raises(HTTPException, match="protection") as exc:
        regrid.regrid(regrid.Regrid(score=score, bpm=120, first=0, align=True, subdivision=2))
    assert exc.value.status_code == 409
    with pytest.raises(ValueError, match="protection"):
        rewrite(Reading(score=score, meter="2/4", rate="same"))
    assert score.bars[0].protected
