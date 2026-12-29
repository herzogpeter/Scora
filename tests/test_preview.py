from fastapi.testclient import TestClient

from server import preview
from server.main import app
from server.study import study


def test_pdf_fallback_and_settings_validation(monkeypatch):
    c = TestClient(app)
    p = study().model_dump()
    monkeypatch.setattr(preview, "binary", lambda: None)
    assert c.post("/api/export/pdf", json=p).status_code == 503
    for key, value in [("breaks", [24]), ("paper", "blah"), ("staff_size", 25), ("system_bars", -1)]:
        invalid = p | {"layout": {key: value}}
        assert c.post("/api/export/pdf", json=invalid).status_code == 422


def test_local_pdf_if_installed():
    if not preview.binary():
        import pytest

        pytest.skip("Optional LilyPond is unavailable")
    p = study()
    p.layout.breaks = [5, 9]
    p.layout.system_bars = 4
    p.bars[0].parts[0][0].lyric = "Test"
    result = TestClient(app).post("/api/export/pdf", json=p.model_dump())
    assert result.status_code == 200 and result.headers["content-type"] == "application/pdf"
    assert result.content.startswith(b"%PDF-")
