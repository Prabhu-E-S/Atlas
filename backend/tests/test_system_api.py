"""Contract, error envelope, CORS, and secret-safety tests for Phase 02 /api/v1 routes."""

from pathlib import Path

from fastapi import APIRouter
from fastapi.testclient import TestClient
from pydantic import BaseModel, Field

from app.core.config import Settings
from app.core.errors import AtlasAPIError
from app.main import create_app


def _make_settings() -> Settings:
    return Settings(
        app_env="test",
        frontend_origin="http://127.0.0.1:5173",
        database_url="postgresql+psycopg://atlas_user:super_secret_pw@127.0.0.1:5432/atlas",
        ollama_base_url="http://127.0.0.1:11434",
        data_dir=Path("D:/SensitiveLocalUserPath/AtlasData"),
    )


def test_system_status_contract_and_no_secret_leakage() -> None:
    """GET /api/v1/system/status returns typed status and excludes env/paths/secrets."""
    client = TestClient(create_app(_make_settings()))

    response = client.get("/api/v1/system/status", headers={"X-Request-ID": "req_test_12345"})

    assert response.status_code == 200
    assert response.headers.get("x-request-id") == "req_test_12345"

    data = response.json()
    assert data["status"] == "ok"
    assert data["request_id"] == "req_test_12345"
    assert data["app_name"] == "ATLAS"
    assert data["version"] == "0.1.0"
    assert data["phase"] == "phase-02"
    assert data["services"]["backend_api"]["status"] == "reachable"
    assert data["services"]["ollama"]["status"] == "not_configured"
    assert data["services"]["database"]["status"] == "not_configured"
    assert data["capabilities"]["system_status"]["available"] is True
    assert data["capabilities"]["chat"]["available"] is False

    raw = response.text
    for forbidden in ("super_secret_pw", "atlas_user", "SensitiveLocalUserPath", "database_url"):
        assert forbidden not in raw


def test_not_found_returns_consistent_error_envelope() -> None:
    """Unknown API route returns standardized ErrorResponse with request_id."""
    client = TestClient(create_app(_make_settings()))

    response = client.get("/api/v1/does-not-exist")

    assert response.status_code == 404
    body = response.json()
    assert body["code"] == "not_found"
    assert isinstance(body["message"], str) and body["message"]
    assert isinstance(body["request_id"], str) and len(body["request_id"]) >= 8
    assert response.headers.get("x-request-id") == body["request_id"]


def test_validation_and_domain_and_unhandled_errors_match_contract() -> None:
    """Validation, domain, and 500 errors follow ErrorResponse without stack traces."""
    app = create_app(_make_settings())
    test_router = APIRouter(prefix="/api/v1/_contract_test")

    class SampleBody(BaseModel):
        limit: int = Field(ge=1, le=10)

    @test_router.post("/validate")
    def validate_endpoint(payload: SampleBody) -> dict[str, int]:
        return {"limit": payload.limit}

    @test_router.get("/domain-error")
    def domain_error_endpoint() -> None:
        raise AtlasAPIError(code="custom_denied", message="Action not allowed.", status_code=403)

    @test_router.get("/crash")
    def crash_endpoint() -> None:
        raise RuntimeError("sensitive internal stack detail xyz123")

    app.include_router(test_router)
    client = TestClient(app, raise_server_exceptions=False)

    val_resp = client.post("/api/v1/_contract_test/validate", json={"limit": 99})
    assert val_resp.status_code == 422
    val_body = val_resp.json()
    assert val_body["code"] == "validation_error"
    assert val_body["request_id"]
    assert val_body["field_errors"]
    assert val_body["field_errors"][0]["field"].endswith("limit")

    dom_resp = client.get("/api/v1/_contract_test/domain-error")
    assert dom_resp.status_code == 403
    dom_body = dom_resp.json()
    assert dom_body["code"] == "custom_denied"
    assert dom_body["message"] == "Action not allowed."
    assert dom_body["request_id"]

    crash_resp = client.get("/api/v1/_contract_test/crash")
    assert crash_resp.status_code == 500
    crash_body = crash_resp.json()
    assert crash_body["code"] == "internal_error"
    assert crash_body["message"] == "An unexpected internal error occurred."
    assert crash_body["request_id"]
    assert "xyz123" not in crash_resp.text
    assert "Traceback" not in crash_resp.text


def test_cors_for_api_v1_system_status() -> None:
    """CORS accepts exact configured localhost origin and rejects unrelated origins."""
    client = TestClient(create_app(_make_settings()))

    allowed = client.get(
        "/api/v1/system/status",
        headers={"Origin": "http://127.0.0.1:5173"},
    )
    assert allowed.status_code == 200
    assert allowed.headers.get("access-control-allow-origin") == "http://127.0.0.1:5173"

    rejected = client.get(
        "/api/v1/system/status",
        headers={"Origin": "http://malicious.localhost:9999"},
    )
    assert rejected.status_code == 200
    assert "access-control-allow-origin" not in rejected.headers

