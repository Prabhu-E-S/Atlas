"""Phase 05 tests: knowledge schema, relationships, ContextService, provenance, and conflicts."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import inspect

from alembic import command
from app.core.config import Settings
from app.database.engine import DatabaseManager
from app.main import create_app

BACKEND_DIR = Path(__file__).resolve().parents[1]


def _upgrade_head(db_url: str) -> None:
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    command.upgrade(cfg, "head")


def _downgrade_base(db_url: str) -> None:
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    command.downgrade(cfg, "base")


def _make_client(tmp_path: Path, name: str) -> tuple[TestClient, object]:
    db_url = f"sqlite+pysqlite:///{(tmp_path / name).as_posix()}"
    _upgrade_head(db_url)
    cfg = Settings(
        app_env="test",
        database_url=db_url,
        ollama_base_url=None,
    )
    app = create_app(cfg)
    return TestClient(app), app


def test_knowledge_migration_builds_all_tables_from_zero(tmp_path: Path) -> None:
    """Alembic 0001 + 0002 builds and tears down all Phase 05 tables cleanly."""
    db_url = f"sqlite+pysqlite:///{(tmp_path / 'knowledge_mig.db').as_posix()}"
    _upgrade_head(db_url)

    manager = DatabaseManager(database_url=db_url, allow_sqlite=True)
    try:
        health = manager.check_health()
        assert health.status == "reachable"
        assert health.schema_ready is True
        assert health.context_schema_ready is True

        assert manager.engine is not None
        tables = set(inspect(manager.engine).get_table_names())
        expected = {
            "conversations",
            "messages",
            "source_records",
            "projects",
            "people",
            "tasks",
            "decisions",
            "calendar_events",
            "relationships",
            "evidence_links",
        }
        assert expected <= tables
    finally:
        manager.dispose()

    _downgrade_base(db_url)
    manager_after = DatabaseManager(database_url=db_url, allow_sqlite=True)
    try:
        assert manager_after.check_health().context_schema_ready is False
    finally:
        manager_after.dispose()


def test_relationship_shape_validation_and_metadata_safety(tmp_path: Path) -> None:
    """Enforces controlled relationship shapes, entity existence, and safe source metadata."""
    client, app = _make_client(tmp_path, "rel_rules.db")
    try:
        # Sensitive metadata rejected
        bad_src = client.post(
            "/api/v1/context/sources",
            json={
                "source_type": "manual",
                "external_id": "bad-1",
                "metadata": {"oauth_access_token": "leak"},
            },
        )
        assert bad_src.status_code == 422
        assert bad_src.json()["code"] == "unsafe_source_metadata"

        proj = client.post("/api/v1/projects", json={"name": "ATLAS Core"}).json()
        task1 = client.post("/api/v1/tasks", json={"title": "Build context layer"}).json()
        task2 = client.post("/api/v1/tasks", json={"title": "Add UI views"}).json()

        # Valid relationship succeeds
        rel_ok = client.post(
            "/api/v1/context/relationships",
            json={
                "subject_type": "task",
                "subject_id": task2["id"],
                "predicate": "depends_on",
                "object_type": "task",
                "object_id": task1["id"],
            },
        )
        assert rel_ok.status_code == 201

        # Invalid shape rejected (project cannot belong_to_project task)
        rel_bad_shape = client.post(
            "/api/v1/context/relationships",
            json={
                "subject_type": "project",
                "subject_id": proj["id"],
                "predicate": "belongs_to_project",
                "object_type": "task",
                "object_id": task1["id"],
            },
        )
        assert rel_bad_shape.status_code == 422
        assert rel_bad_shape.json()["code"] == "invalid_relationship_shape"

        # Self-cycle rejected
        rel_cycle = client.post(
            "/api/v1/context/relationships",
            json={
                "subject_type": "task",
                "subject_id": task1["id"],
                "predicate": "blocks",
                "object_type": "task",
                "object_id": task1["id"],
            },
        )
        assert rel_cycle.status_code == 422
        assert rel_cycle.json()["code"] == "invalid_relationship_cycle"

        # Non-existent target rejected (404)
        rel_missing = client.post(
            "/api/v1/context/relationships",
            json={
                "subject_type": "task",
                "subject_id": task1["id"],
                "predicate": "belongs_to_project",
                "object_type": "project",
                "object_id": "00000000-0000-0000-0000-000000000000",
            },
        )
        assert rel_missing.status_code == 404
    finally:
        app.state.db_manager.dispose()  # type: ignore[attr-defined]


def test_context_service_retrieves_task_project_and_evidence(tmp_path: Path) -> None:
    """Context endpoints retrieve bounded ContextPackage with source provenance."""
    client, app = _make_client(tmp_path, "context_lookup.db")
    try:
        src = client.post(
            "/api/v1/context/sources",
            json={
                "source_type": "document",
                "external_id": "handbook-p20",
                "title": "ATLAS Spec",
                "uri": "docs/handbook.pdf#page=20",
                "content_hash": "sha256:abc123",
            },
        ).json()

        proj = client.post(
            "/api/v1/projects",
            json={
                "name": "ATLAS Knowledge Layer",
                "description": "Structured context and provenance",
                "source_record_id": src["id"],
                "excerpt_ref": "Phase 05 Objective",
            },
        ).json()

        due = (datetime.now(UTC) + timedelta(days=2)).isoformat()
        task = client.post(
            "/api/v1/tasks",
            json={
                "title": "Implement EvidenceLink traceability",
                "priority": "high",
                "due_at": due,
                "project_id": proj["id"],
                "source_record_id": src["id"],
                "excerpt_ref": "Instruction #5",
                "extraction_method": "rule_extracted",
                "is_derived": True,
                "confidence": 0.92,
            },
        ).json()

        assert task["project_id"] == proj["id"]
        assert task["project_name"] == "ATLAS Knowledge Layer"
        assert len(task["evidence"]) == 1
        assert task["evidence"][0]["source_record_id"] == src["id"]
        assert task["evidence"][0]["is_derived"] is True

        # Tasks API response includes evidence references
        tasks_list = client.get(f"/api/v1/tasks?project_id={proj['id']}").json()
        assert tasks_list["total"] == 1
        assert tasks_list["items"][0]["evidence"][0]["external_id"] == "handbook-p20"

        # Project ContextPackage returns typed entities, relationships, and warnings
        ctx = client.get(f"/api/v1/projects/{proj['id']}/context").json()
        assert ctx["query"] == "project:ATLAS Knowledge Layer"
        entity_types = {e["entity_type"] for e in ctx["entities"]}
        assert {"project", "task"} <= entity_types
        assert any(r["predicate"] == "belongs_to_project" for r in ctx["relationships"])
        assert any(ev["source_record_id"] == src["id"] for ev in ctx["evidence"])
        assert any(w["code"] == "derived_fact" for w in ctx["warnings"])

        # Source lookup traces back to linked project and task
        lookup = client.get(f"/api/v1/context/sources/{src['id']}").json()
        assert lookup["source_record"]["external_id"] == "handbook-p20"
        linked_ids = {ent["id"] for ent in lookup["linked_entities"]}
        assert {proj["id"], task["id"]} <= linked_ids

        # Timeline & query endpoints
        timeline = client.get(f"/api/v1/context/timeline?project_id={proj['id']}").json()
        assert any(ent["id"] == task["id"] for ent in timeline["entities"])

        search = client.get("/api/v1/context/query?q=EvidenceLink").json()
        assert any(ent["id"] == task["id"] for ent in search["entities"])
    finally:
        app.state.db_manager.dispose()  # type: ignore[attr-defined]


def test_conflict_and_superseded_decision_preserve_history(tmp_path: Path) -> None:
    """Contradictory sources flag conflict without overwriting; decisions keep lineage."""
    client, app = _make_client(tmp_path, "conflicts.db")
    try:
        src1 = client.post(
            "/api/v1/context/sources",
            json={
                "source_type": "gmail",
                "external_id": "msg-100",
                "title": "Email: deadline Friday",
            },
        ).json()
        src2 = client.post(
            "/api/v1/context/sources",
            json={
                "source_type": "calendar",
                "external_id": "evt-200",
                "title": "Calendar: deadline Monday",
                "freshness_status": "stale",
            },
        ).json()

        proj = client.post("/api/v1/projects", json={"name": "Release Prep"}).json()
        task = client.post(
            "/api/v1/tasks",
            json={
                "title": "Submit milestone report",
                "project_id": proj["id"],
                "source_record_id": src1["id"],
                "excerpt_ref": "Email says Friday 5pm",
            },
        ).json()

        # Report contradicting source evidence
        flagged = client.post(
            "/api/v1/context/conflicts",
            json={
                "record_type": "task",
                "record_id": task["id"],
                "conflicting_source_record_id": src2["id"],
                "conflict_note": "Email says Friday while Calendar lists Monday.",
                "excerpt_ref": "Calendar event date Monday",
            },
        )
        assert flagged.status_code == 200
        assert flagged.json()["review_status"] == "conflicting"

        # Both evidence records are preserved
        ev_list = client.get(f"/api/v1/context/evidence/task/{task['id']}").json()
        assert len(ev_list) == 2
        assert {ev["source_record_id"] for ev in ev_list} == {src1["id"], src2["id"]}
        assert any(ev["conflict_flag"] is True for ev in ev_list)

        # Project context surfaces BOTH conflict and stale_evidence warnings
        ctx = client.get(f"/api/v1/projects/{proj['id']}/context").json()
        warning_codes = {w["code"] for w in ctx["warnings"]}
        assert {"conflict", "stale_evidence"} <= warning_codes

        # Decisions preserve superseded history rather than overwriting
        d1 = client.post(
            "/api/v1/context/decisions",
            json={
                "title": "Vector fallback strategy",
                "decision_text": "Use pgvector if installed.",
                "project_id": proj["id"],
            },
        ).json()
        d2 = client.post(
            f"/api/v1/context/decisions/{d1['id']}/supersede",
            json={
                "title": "Vector fallback strategy",
                "decision_text": "Use exact-scan local fallback on Windows.",
                "project_id": proj["id"],
            },
        ).json()
        assert d2["status"] == "active"

        ctx_after = client.get(f"/api/v1/projects/{proj['id']}/context").json()
        decisions_in_ctx = [
            e for e in ctx_after["entities"] if e["entity_type"] == "decision"
        ]
        by_id = {d["id"]: d for d in decisions_in_ctx}
        assert by_id[d1["id"]]["status"] == "superseded"
        assert by_id[d1["id"]]["metadata"]["superseded_by_id"] == d2["id"]
        assert by_id[d2["id"]]["status"] == "active"
    finally:
        app.state.db_manager.dispose()  # type: ignore[attr-defined]
