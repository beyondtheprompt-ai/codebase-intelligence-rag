"""The API is alive and its lifespan wiring works."""

from fastapi.testclient import TestClient

from app.main import app


def test_health_returns_ok():
    # The context manager runs the lifespan, which creates the data directories.
    with TestClient(app) as client:
        response = client.get("/health")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["version"]


def test_health_reports_embedded_vector_store_by_default():
    """Phases 0-4 run without a Qdrant server; this guards that default."""
    with TestClient(app) as client:
        body = client.get("/health").json()

    assert body["vector_store"] == "qdrant-embedded"
