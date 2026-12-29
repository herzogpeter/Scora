import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from server import main
from server.assignment import Exchange, exchange, merge
from server.music import Bar, Note, grid
from server.study import study


def example():
    return Bar(
        parts=[
            [Note(p="C5", d=4), Note(p="D5", d=6), Note(p="R", d=6)],
            [Note(p="C4", d=8), Note(p="A4", d=8)],
            [Note(p="R", d=16)],
            [Note(p="C3", d=16)],
        ]
    )


def test_exchange_partial_overlap_is_lossless_and_pinned():
    bar = example()
    before = grid(bar)
    after = exchange(Exchange(bar=bar, source=0, index=1, target=1))
    assert grid(after)[0] == before[0][:4] + before[1][4:10] + before[0][10:]
    assert grid(after)[1] == before[1][:4] + before[0][4:10] + before[1][10:]
    assert [n.locked for n in after.parts[0]] == [False, True, True, False]
    assert grid(bar) == before
    with pytest.raises(ValidationError):
        Exchange(bar=bar, source=1, index=2, target=2)


def test_rerun_respects_swaps_and_silence(tmp_path, monkeypatch):
    p = study()
    p.bars[0] = exchange(Exchange(bar=example(), source=0, index=1, target=2))
    p.bars[0].figures = {0: "6"}
    p.bars[0].figures_edited = True
    estimates = [example() for _ in p.bars]
    estimates[0].parts[0] = [Note(p="G4", d=16, confidence=0.4)]
    out = merge(p, estimates)
    assert grid(out.bars[0])[0] == ["G4"] * 4 + ["R"] * 6 + ["G4"] * 6
    assert grid(out.bars[0])[2][4:10] == ["D5"] * 6
    assert out.bars[0].figures == {0: "6"}
    monkeypatch.setattr(main, "DATA", tmp_path)
    (tmp_path / "study").mkdir()
    main.persist(p)
    monkeypatch.setattr(main.audio, "reassign", lambda *_: estimates)
    res = TestClient(main.app).post("/api/reanalyze/2", json=p.model_dump())
    assert res.status_code == 200 and res.json() == out.model_dump(mode="json")
    assert (tmp_path / "study" / "project.json").read_text() == p.model_dump_json()


def test_syllables_stay_at_vocal_attacks():
    bar = example()
    bar.parts[0][0].lyric = "text"
    swapped = exchange(Exchange(bar=bar, source=0, index=0, target=1))
    assert swapped.parts[0][0].lyric == "text"
    assert not any(n.lyric for n in swapped.parts[1])
    with pytest.raises(ValueError, match="syllable"):
        exchange(Exchange(bar=bar, source=0, index=0, target=2))


def test_pinned_tie_includes_next_measure_and_engraving_splits():
    from server.assignment import span

    p = study()
    p.bars[0].parts[0] = [Note(p="D4", d=16, tie=True, locked=True)]
    p.bars[0].slurs = []
    p.bars[1].parts[0][0].p = "D4"
    after = merge(p, study().bars)
    assert after.bars[0].parts[0][0].tie
    assert after.bars[1].parts[0][0].p == "D4" and after.bars[1].parts[0][0].locked
    pieces = list(span(p.bars[0].parts[0], 0, 5))
    assert [n.tie for n in pieces] == [True, False]
