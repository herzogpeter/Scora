from fastapi.testclient import TestClient

from server.main import app
from server.rules import evaluate
from server.study import study


def test_editor_realization_style():
    c = TestClient(app)
    p = study()
    p.bars[0].keyboard = {0: ["D4", "F4", "A4", "D5"]}
    p.continuo_style = "sparse"
    p.bars[0].figures[0] = "#5"
    res = c.post("/api/continuo/0", json=p.model_dump())
    assert res.json()[0][2] == p.bars[0].keyboard[0]
    flags = {f["rule"] for f in evaluate(p)["flags"] if f["bar"] == 0}
    assert {"keyboard_figures", "texture"} <= flags
    p.continuo_style = "full"
    assert "texture" not in {
        f["rule"] for f in evaluate(p)["flags"] if f["bar"] == 0 and f["tick"] == 0
    }
    p.bars[0].keyboard[0] = ["A4", "A4"]
    assert c.post("/api/continuo/0", json=p.model_dump()).status_code == 422
