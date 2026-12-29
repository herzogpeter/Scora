from server.music import Project
from server.rules import evaluate
from server.study import study


def test_dismissals_and_report_follow_evidence():
    p = study()
    r = evaluate(p)
    assert len(r["flags"]) == 6
    f = next(f for f in r["flags"] if f["rule"] == "figures")
    assert f["severity"] == "medium"
    p.accepted.append(f["id"])
    p = Project.model_validate_json(p.model_dump_json())
    accepted = evaluate(p)
    assert accepted["dismissed"] == [f]
    assert accepted["score"] > r["score"]
    assert "5 open findings" in accepted["editorial"]
    assert f["id"] not in accepted["editorial"]
    p.bars[f["bar"]].figures[f["tick"]] = "b7"
    assert not evaluate(p)["dismissed"]
    p.ignored.append("figures")
    updated = evaluate(p)
    assert updated["dismissed"]
    assert all(f["rule"] != "figures" for f in updated["flags"])
    assert "Ignored rules · 1" in updated["editorial"]
    assert "https://" in updated["editorial"]
    assert not evaluate(study())["dismissed"]


def test_scores_and_reports_with_no_active_findings():
    p = study()
    p.ignored = list(evaluate(p)["rules"])
    r = evaluate(p)
    assert not r["flags"] and r["score"] == 100
    assert "No open findings" in r["editorial"]
