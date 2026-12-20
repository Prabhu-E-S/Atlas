"""Health endpoint and configuration smoke tests for Phase 01."""

from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app


def test_health_live_returns_ok_without_leaking_internals() -> None:
    """GET /health/live returns process status and excludes secrets or env vars."""
    settings = Settings(
        app_env="test",
        database_url="postgresql+psycopg://secret_user:secret_pass@127.0.0.1:5432/atlas",
        ollama_base_url="http://127.0.0.1:11434",
    )
    client = TestClient(create_app(settings))

    response = client.get("/health/live")

    assert response.status_code == 200
    payload = response.json()
    assert payload == {
        "status": "ok",
        "service": "atlas-backend",
        "version": "1.0.0",
    }
    raw_text = response.text
    assert "secret_user" not in raw_text
    assert "secret_pass" not in raw_text
    assert "database_url" not in raw_text


def test_health_ready_reports_deferred_dependencies_without_crashing() -> None:
    """GET /health/ready reports deferred services cleanly when unconfigured."""
    settings = Settings(app_env="test", database_url=None, ollama_base_url=None)
    client = TestClient(create_app(settings))

    response = client.get("/health/ready")

    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "ready"
    assert payload["dependencies"]["database"]["status"] == "not_configured"
    assert payload["dependencies"]["ollama"]["status"] == "not_configured"


def test_cors_allows_configured_frontend_origin_and_rejects_other() -> None:
    """CORS allows only the configured loopback frontend origin."""
    settings = Settings(app_env="test", frontend_origin="http://127.0.0.1:5173")
    client = TestClient(create_app(settings))

    allowed = client.get("/health/live", headers={"Origin": "http://127.0.0.1:5173"})
    assert allowed.status_code == 200
    assert allowed.headers.get("access-control-allow-origin") == "http://127.0.0.1:5173"

    rejected = client.get("/health/live", headers={"Origin": "http://evil.example.com"})
    assert rejected.status_code == 200
    assert "access-control-allow-origin" not in rejected.headers

