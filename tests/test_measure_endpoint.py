from fastapi.testclient import TestClient

from server.main import app
from server.study import study


def test_local_measurement_only():
    client = TestClient(app)
    ref = study().model_dump(mode="json")
    inferred = study()
    inferred.bars[0].parts[1][0].p = "R"
    response = client.post(
        "/api/accuracy", json={"project": inferred.model_dump(mode="json"), "reference": ref}
    )
    assert response.status_code == 200
    assert response.json()["exact"]["matched"] == 383
    assert response.json()["exact"]["recall"] < 1
    assert client.post("/api/accuracy", json={"project": ref}).status_code == 422
