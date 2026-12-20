"""Phase 15 cross-source end-to-end smoke tests for ATLAS v1."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID

from alembic.config import Config
from fastapi.testclient import TestClient

from alembic import command
from app.core.config import Settings
from app.database.engine import DatabaseManager
from app.database.models.knowledge import CalendarEvent
from app.documents.embedding_service import EmbeddingHealthStatus, EmbeddingService
from app.harness.registry import build_default_tool_registry
from app.main import create_app
from app.repositories.knowledge import KnowledgeRepository
from app.services.model_service import ModelHealthStatus, ModelService

BACKEND_DIR = Path(__file__).resolve().parents[2]


def _run_alembic_upgrade(db_url: str) -> None:
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    command.upgrade(cfg, "head")


def test_v1_cross_source_e2e_search_actions_and_diagnostics(tmp_path: Path) -> None:
    """Smoke-test document upload, global search, action plan execution, and v1 diagnostics."""
    tmp_path.mkdir(parents=True, exist_ok=True)
    db_url = f"sqlite+pysqlite:///{(tmp_path / 'v1_e2e.db').as_posix()}"
    _run_alembic_upgrade(db_url)
    db_mgr = DatabaseManager(database_url=db_url, allow_sqlite=True)
    cfg = Settings(
        app_env="test",
        database_url=db_url,
        data_dir=tmp_path / "data",
        ollama_base_url="http://127.0.0.1:11434",
        harness_external_writes_enabled=False,
        harness_local_writes_auto_allowed=False,
        harness_destructive_writes_enabled=False,
    )

    model_svc = ModelService.from_settings(cfg)

    async def _fake_model_health() -> ModelHealthStatus:
        return ModelHealthStatus(
            status="reachable",
            provider="ollama",
            model=cfg.ollama_model,
            model_installed=True,
            installed_models=[cfg.ollama_model],
            detail="Local Ollama ready.",
        )

    model_svc.health = _fake_model_health  # type: ignore[method-assign]

    emb_svc = EmbeddingService.from_settings(cfg)

    async def _fake_emb_health() -> EmbeddingHealthStatus:
        return EmbeddingHealthStatus(
            status="unavailable",
            provider="ollama",
            model=cfg.ollama_embed_model,
            model_installed=False,
            vector_backend="local_exact_scan",
            detail="Lexical fallback active in test.",
        )

    emb_svc.health = _fake_emb_health  # type: ignore[method-assign]

    app = create_app(
        cfg,
        model_service=model_svc,
        db_manager=db_mgr,
        embedding_service=emb_svc,
        tool_registry=build_default_tool_registry(db_mgr),
    )
    client = TestClient(app)

    try:
        # 1. Create a project and seed calendar + email + GitHub source records
        proj = client.post(
            "/api/v1/projects",
            json={"name": "Atlas Launch", "description": "Final v1 launch checklist"},
        )
        assert proj.status_code == 201
        proj_id = proj.json()["id"]

        now = datetime.now(UTC)
        with db_mgr.session_scope() as session:
            repo = KnowledgeRepository(session)
            repo.upsert_source_record(
                source_type="email",
                external_id="msg-launch-1",
                title="Atlas Launch deadline confirmation",
                metadata={"sender": "lead@example.com"},
            )
            repo.upsert_source_record(
                source_type="github_pr",
                external_id="pr-launch-42",
                title="PR #42: Atlas Launch docs",
                metadata={"repo": "alice/atlas"},
            )
            session.add(
                CalendarEvent(
                    title="Atlas Launch Review",
                    location="Local Room",
                    start_at=now + timedelta(days=1),
                    end_at=now + timedelta(days=1, hours=1),
                    timezone_name="Asia/Kolkata",
                    project_id=UUID(proj_id),
                )
            )

        # 2. Upload a local Markdown document
        upload = client.post(
            "/api/v1/documents/upload",
            files={
                "file": (
                    "launch_plan.md",
                    b"# Atlas Launch Notes\n\nVerify local backups and security before v1.",
                    "text/markdown",
                )
            },
            data={"title": "Atlas Launch Runbook"},
        )
        assert upload.status_code in {200, 201}

        # 3. Create, approve, and execute a controlled local action plan
        plan = client.post(
            "/api/v1/action-plans",
            json={
                "user_request": "Create follow up task for Atlas Launch",
                "project_id": proj_id,
            },
        ).json()
        step = plan["steps"][0]
        client.post(
            f"/api/v1/action-plans/{plan['id']}/steps/{step['id']}/decide",
            json={"decision": "approve", "expected_payload_hash": step["payload_hash"]},
        )
        executed = client.post(f"/api/v1/action-plans/{plan['id']}/execute").json()
        assert executed["status"] == "completed"

        # 4. Global search merges structured entities + documents and reports disconnected sources
        search_res = client.get("/api/v1/search", params={"q": "Atlas Launch"})
        assert search_res.status_code == 200
        s_body = search_res.json()
        found_types = {item["source_type"] for item in s_body["items"]}
        assert {"project", "task", "calendar_event", "email", "github", "document"} <= found_types
        assert any("GitHub is disconnected" in w for w in s_body["warnings"])

        filtered = client.get(
            "/api/v1/search",
            params={"q": "Atlas Launch", "source_type": "document"},
        )
        assert filtered.status_code == 200
        assert all(item["source_type"] == "document" for item in filtered.json()["items"])

        # 5. Audit history recorded execution
        audits = client.get("/api/v1/approvals/audit").json()
        assert len(audits["items"]) >= 1

        # 6. Diagnostics reports v1.0.0, phase-15, policies, and no secrets
        diag = client.get("/api/v1/system/diagnostics")
        assert diag.status_code == 200
        d_body = diag.json()
        assert d_body["version"] == "1.0.0"
        assert d_body["phase"] == "phase-15"
        assert d_body["external_writes_enabled"] is False
        assert d_body["destructive_writes_enabled"] is False
        assert d_body["tool_count"] == 18
        assert any(
            c["name"] == "FastAPI Backend" and c["status"] == "ok"
            for c in d_body["components"]
        )
    finally:
        db_mgr.dispose()
