"""Phase 12 tests: controlled ActionPlan planning, hash approvals, safety, and recovery."""

from __future__ import annotations

import asyncio
from pathlib import Path
from uuid import UUID

from alembic.config import Config
from fastapi.testclient import TestClient
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import inspect, select

from alembic import command
from app.core.config import Settings
from app.database.engine import DatabaseManager
from app.database.models.actions import ActionStepRow, LocalActionArtifactRow
from app.database.models.knowledge import Task
from app.database.models.runtime import AuditEvent
from app.harness.approval_service import ApprovalService, compute_payload_hash
from app.harness.definitions import (
    ToolDefinition,
    ToolExecutionContext,
    ToolHandlerResult,
)
from app.harness.registry import build_default_tool_registry
from app.main import create_app

BACKEND_DIR = Path(__file__).resolve().parents[1]


def _run_alembic_upgrade(db_url: str, revision: str = "head") -> None:
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    command.upgrade(cfg, revision)


def _run_alembic_downgrade(db_url: str, revision: str) -> None:
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    command.downgrade(cfg, revision)


class _ExternalActionInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    target_ref: str = Field(min_length=1)
    summary: str = Field(min_length=1)


def _build_test_client(
    tmp_path: Path,
    *,
    external_writes_enabled: bool = False,
    local_writes_auto_allowed: bool = False,
    destructive_writes_enabled: bool = False,
    extra_tools: list[ToolDefinition] | None = None,
) -> tuple[TestClient, DatabaseManager]:
    tmp_path.mkdir(parents=True, exist_ok=True)
    db_url = f"sqlite+pysqlite:///{(tmp_path / 'actions.db').as_posix()}"
    _run_alembic_upgrade(db_url)
    db_mgr = DatabaseManager(database_url=db_url, allow_sqlite=True)
    reg = build_default_tool_registry(db_mgr)
    if extra_tools:
        reg._frozen = False
        for tool in extra_tools:
            reg.register(tool)
        reg.freeze()

    cfg = Settings(
        app_env="test",
        database_url=db_url,
        data_dir=tmp_path / "data",
        ollama_base_url="http://127.0.0.1:11434",
        harness_external_writes_enabled=external_writes_enabled,
        harness_local_writes_auto_allowed=local_writes_auto_allowed,
        harness_destructive_writes_enabled=destructive_writes_enabled,
    )
    app = create_app(cfg, db_manager=db_mgr, tool_registry=reg)
    return TestClient(app), db_mgr


def test_action_plans_migration_roundtrip_and_system_status(tmp_path: Path) -> None:
    """Migration 0009 builds action tables cleanly, downgrades to 0008, and re-upgrades."""
    db_url = f"sqlite+pysqlite:///{(tmp_path / 'mig_0009.db').as_posix()}"
    _run_alembic_upgrade(db_url)
    mgr = DatabaseManager(database_url=db_url, allow_sqlite=True)
    try:
        tables = set(inspect(mgr.engine).get_table_names())
        assert {"action_plans", "action_steps", "local_action_artifacts"} <= tables
        health = mgr.check_health()
        assert health.actions_schema_ready is True
    finally:
        mgr.dispose()

    _run_alembic_downgrade(db_url, "0008_google_integration")
    mgr2 = DatabaseManager(database_url=db_url, allow_sqlite=True)
    try:
        tables2 = set(inspect(mgr2.engine).get_table_names())
        assert "action_plans" not in tables2
        assert mgr2.check_health().actions_schema_ready is False
    finally:
        mgr2.dispose()

    _run_alembic_upgrade(db_url, "head")
    client, db_mgr = _build_test_client(tmp_path / "app")
    try:
        res = client.get("/api/v1/system/status")
        assert res.status_code == 200
        body = res.json()
        assert body["phase"] in {"phase-12", "phase-13", "phase-14", "phase-15"}
        assert body["services"]["database"]["status"] == "reachable"
        assert body["capabilities"]["action_execution"]["available"] is True
    finally:
        db_mgr.dispose()


def test_planner_validation_and_intent_planning(tmp_path: Path) -> None:
    """Planner rejects unknown tools / extra fields and creates validated multi-step plans."""
    client, db_mgr = _build_test_client(tmp_path)
    try:
        unknown = client.post(
            "/api/v1/action-plans",
            json={
                "user_request": "Run unknown tool",
                "proposals": [
                    {
                        "action_type": "arbitrary_shell",
                        "tool_name": "unregistered_shell_exec",
                        "target": "system:shell",
                        "arguments": {"cmd": "rm -rf /"},
                        "expected_effects": "Should fail.",
                    }
                ],
            },
        )
        assert unknown.status_code == 400
        assert unknown.json()["code"] == "action_tool_not_registered"

        bad_args = client.post(
            "/api/v1/action-plans",
            json={
                "user_request": "Bad schema field",
                "proposals": [
                    {
                        "action_type": "create_local_task",
                        "tool_name": "create_local_task",
                        "target": "task:demo",
                        "arguments": {"title": "Valid", "injected_flag": True},
                        "expected_effects": "Create task.",
                    }
                ],
            },
        )
        assert bad_args.status_code == 422
        assert bad_args.json()["code"] == "action_invalid_arguments"

        planned = client.post(
            "/api/v1/action-plans",
            json={
                "user_request": (
                    "Draft an urgent follow up email to alice@example.com "
                    "and save a summary note"
                )
            },
        )
        assert planned.status_code == 201
        plan = planned.json()
        assert plan["status"] == "awaiting_approval"
        tools = [s["tool_name"] for s in plan["steps"]]
        assert tools == ["prepare_unsent_draft", "create_local_task", "save_local_note"]
        assert plan["steps"][1]["arguments"]["priority"] == "high"
        assert plan["steps"][2]["prerequisites"] == ["1"]
        for step in plan["steps"]:
            assert step["risk_class"] == "local_reversible"
            assert step["reversible"] is True
            assert len(step["payload_hash"]) == 64
            assert step["approval_id"] is not None
            assert step["status"] == "awaiting_approval"
    finally:
        db_mgr.dispose()


def test_policy_gates_external_destructive_and_local_auto_policy(tmp_path: Path) -> None:
    """External and destructive actions stay denied; untrusted input overrides local auto-allow."""
    ext_calls = {"count": 0}
    destr_calls = {"count": 0}

    def _ext_handler(args: BaseModel, ctx: ToolExecutionContext) -> ToolHandlerResult:
        del args, ctx
        ext_calls["count"] += 1
        return ToolHandlerResult(data={"sent": True})

    def _destr_handler(args: BaseModel, ctx: ToolExecutionContext) -> ToolHandlerResult:
        del args, ctx
        destr_calls["count"] += 1
        return ToolHandlerResult(data={"deleted": True})

    extras = [
        ToolDefinition(
            name="send_external_stub",
            description="External mutation disabled by default.",
            input_schema=_ExternalActionInput,
            permission_class="external_write",
            owner="test",
            handler=_ext_handler,
        ),
        ToolDefinition(
            name="destroy_local_stub",
            description="Destructive mutation disabled in v1.",
            input_schema=_ExternalActionInput,
            permission_class="destructive",
            owner="test",
            handler=_destr_handler,
        ),
    ]
    client, db_mgr = _build_test_client(
        tmp_path,
        external_writes_enabled=False,
        local_writes_auto_allowed=True,
        destructive_writes_enabled=False,
        extra_tools=extras,
    )
    try:
        # 1. External write denied even after explicit approval
        ext_plan = client.post(
            "/api/v1/action-plans",
            json={
                "user_request": "Try external call",
                "proposals": [
                    {
                        "action_type": "send_external_stub",
                        "tool_name": "send_external_stub",
                        "target": "email:bob@example.com",
                        "arguments": {"target_ref": "bob", "summary": "hi"},
                        "expected_effects": "Would send externally.",
                        "account_label": "gmail:test",
                    }
                ],
            },
        ).json()
        ext_step = ext_plan["steps"][0]
        assert ext_step["risk_class"] == "external_write"
        assert ext_step["reversible"] is False
        client.post(
            f"/api/v1/action-plans/{ext_plan['id']}/steps/{ext_step['id']}/decide",
            json={"decision": "approve", "expected_payload_hash": ext_step["payload_hash"]},
        )
        ext_exec = client.post(f"/api/v1/action-plans/{ext_plan['id']}/execute").json()
        assert ext_exec["steps"][0]["status"] == "failed"
        assert ext_exec["steps"][0]["error_code"] == "external_mutations_disabled"
        assert ext_calls["count"] == 0

        # 2. Destructive action denied in v1
        des_plan = client.post(
            "/api/v1/action-plans",
            json={
                "user_request": "Try destructive action",
                "proposals": [
                    {
                        "action_type": "destroy_local_stub",
                        "tool_name": "destroy_local_stub",
                        "target": "repo:atlas",
                        "arguments": {"target_ref": "atlas", "summary": "wipe"},
                        "expected_effects": "Would destroy.",
                    }
                ],
            },
        ).json()
        des_step = des_plan["steps"][0]
        assert des_step["risk_class"] == "destructive"
        client.post(
            f"/api/v1/action-plans/{des_plan['id']}/steps/{des_step['id']}/decide",
            json={"decision": "approve", "expected_payload_hash": des_step["payload_hash"]},
        )
        des_exec = client.post(f"/api/v1/action-plans/{des_plan['id']}/execute").json()
        assert des_exec["steps"][0]["status"] == "failed"
        assert des_exec["steps"][0]["error_code"] == "destructive_actions_disabled"
        assert destr_calls["count"] == 0

        # 3. Auto-allowed local_reversible runs when trusted, blocks when untrusted
        trusted = client.post(
            "/api/v1/action-plans",
            json={
                "user_request": "Create local trusted task",
                "untrusted_input_present": False,
            },
        ).json()
        assert trusted["status"] == "ready"
        trusted_done = client.post(f"/api/v1/action-plans/{trusted['id']}/execute").json()
        assert trusted_done["status"] == "completed"

        untrusted = client.post(
            "/api/v1/action-plans",
            json={
                "user_request": "Create task from untrusted email",
                "untrusted_input_present": True,
            },
        ).json()
        untrusted_exec = client.post(
            f"/api/v1/action-plans/{untrusted['id']}/execute"
        ).json()
        assert untrusted_exec["steps"][0]["status"] == "awaiting_approval"
        assert untrusted_exec["steps"][0]["error_code"] == "approval_required"
    finally:
        db_mgr.dispose()


def test_edit_step_invalidates_prior_approval_and_blocks_hash_mismatch(tmp_path: Path) -> None:
    """Editing arguments updates payload_hash, rejects stale approval, and requires review."""
    client, db_mgr = _build_test_client(tmp_path, local_writes_auto_allowed=False)
    try:
        plan = client.post(
            "/api/v1/action-plans",
            json={"user_request": "Create follow up task for Q2 review"},
        ).json()
        step = plan["steps"][0]
        old_hash = step["payload_hash"]
        old_approval_id = step["approval_id"]

        mismatch = client.post(
            f"/api/v1/action-plans/{plan['id']}/steps/{step['id']}/decide",
            json={"decision": "approve", "expected_payload_hash": "0" * 64},
        )
        assert mismatch.status_code == 409
        assert mismatch.json()["code"] == "approval_payload_mismatch"

        approved = client.post(
            f"/api/v1/action-plans/{plan['id']}/steps/{step['id']}/decide",
            json={"decision": "approve", "expected_payload_hash": old_hash},
        )
        assert approved.status_code == 200
        assert approved.json()["steps"][0]["status"] == "approved"

        edited = client.patch(
            f"/api/v1/action-plans/{plan['id']}/steps/{step['id']}",
            json={
                "arguments": {
                    "title": "Edited Q2 Security Signoff",
                    "priority": "high",
                    "source_note": "Edited by reviewer",
                },
                "expected_effects": "Creates edited high-priority local task.",
            },
        )
        assert edited.status_code == 200
        edited_step = edited.json()["steps"][0]
        assert edited_step["payload_hash"] != old_hash
        assert edited_step["status"] == "awaiting_approval"
        assert edited_step["approval_id"] != old_approval_id

        with db_mgr.session_scope() as session:
            audits = list(
                session.scalars(
                    select(AuditEvent).where(
                        AuditEvent.event_type == "approval.invalidated_by_edit"
                    )
                ).all()
            )
            assert len(audits) == 1

        # Cannot execute while invalidated approval awaits fresh sign-off
        blocked = client.post(f"/api/v1/action-plans/{plan['id']}/execute").json()
        assert blocked["steps"][0]["status"] == "awaiting_approval"

        # Approve new hash and execute cleanly
        client.post(
            f"/api/v1/action-plans/{plan['id']}/steps/{step['id']}/decide",
            json={
                "decision": "approve",
                "expected_payload_hash": edited_step["payload_hash"],
            },
        )
        executed = client.post(f"/api/v1/action-plans/{plan['id']}/execute").json()
        assert executed["status"] == "completed"
        assert executed["steps"][0]["result_data"]["title"] == "Edited Q2 Security Signoff"
    finally:
        db_mgr.dispose()


def test_local_execution_update_status_and_idempotency(tmp_path: Path) -> None:
    """Executes local tools, keeps drafts unsent, and deduplicates repeated idempotency keys."""
    client, db_mgr = _build_test_client(tmp_path, local_writes_auto_allowed=False)
    try:
        plan = client.post(
            "/api/v1/action-plans",
            json={
                "user_request": (
                    "Draft email to team@example.com, create task, and log summary note"
                )
            },
        ).json()
        for step in plan["steps"]:
            res = client.post(
                f"/api/v1/action-plans/{plan['id']}/steps/{step['id']}/decide",
                json={"decision": "approve", "expected_payload_hash": step["payload_hash"]},
            )
            assert res.status_code == 200

        done = client.post(f"/api/v1/action-plans/{plan['id']}/execute").json()
        assert done["status"] == "completed"
        draft_step, task_step, note_step = done["steps"]
        assert draft_step["result_data"]["external_sent"] is False
        assert draft_step["result_data"]["status"] == "unsent_review"
        task_id = task_step["result_data"]["task_id"]

        # Verify persisted tasks and local artifacts
        artifacts = client.get("/api/v1/action-plans/artifacts").json()
        assert artifacts["total"] == 2
        assert {item["artifact_type"] for item in artifacts["items"]} == {
            "unsent_draft",
            "local_note",
        }

        # Re-executing the completed plan is a safe idempotent no-op
        re_run = client.post(f"/api/v1/action-plans/{plan['id']}/execute").json()
        assert re_run["status"] == "completed"
        with db_mgr.session_scope() as session:
            tasks = list(session.scalars(select(Task)).all())
            arts = list(session.scalars(select(LocalActionArtifactRow)).all())
            assert len(tasks) == 1
            assert len(arts) == 2

        # Direct second tool call reusing create_local_task idempotency_key deduplicates
        app = client.app
        executor = app.state.tool_execution_service  # type: ignore[union-attr]
        appr_svc = ApprovalService(db_mgr)
        dup_args = dict(task_step["arguments"])
        dup_appr = appr_svc.create_pending_approval(
            tool_name="create_local_task",
            permission_class="local_write",
            normalized_args=dup_args,
            payload_hash=compute_payload_hash("create_local_task", dup_args),
            request_id="dup-check",
            reason="Verify idempotency deduplication.",
        )
        appr_svc.approve(dup_appr.id, note="Approved duplicate check.")
        dup_result = asyncio.run(
            executor.execute(
                tool_name="create_local_task",
                raw_args=dup_args,
                context=ToolExecutionContext(
                    request_id="dup-check",
                    run_id="dup-check",
                    actor="user",
                    approval_id=dup_appr.id,
                ),
            )
        )
        assert dup_result.status == "success"
        assert dup_result.data["deduplicated"] is True
        assert dup_result.data["task_id"] == task_id

        # Second plan transitions created task to done via update_local_task_status
        upd_plan = client.post(
            "/api/v1/action-plans",
            json={
                "user_request": "Complete local task",
                "proposals": [
                    {
                        "action_type": "update_local_task_status",
                        "tool_name": "update_local_task_status",
                        "target": f"task:{task_id}",
                        "arguments": {
                            "task_id": task_id,
                            "status": "done",
                            "note": "Completed in verification.",
                        },
                        "expected_effects": "Marks local task done.",
                    }
                ],
            },
        ).json()
        upd_step = upd_plan["steps"][0]
        client.post(
            f"/api/v1/action-plans/{upd_plan['id']}/steps/{upd_step['id']}/decide",
            json={"decision": "approve", "expected_payload_hash": upd_step["payload_hash"]},
        )
        upd_done = client.post(f"/api/v1/action-plans/{upd_plan['id']}/execute").json()
        assert upd_done["status"] == "completed"
        assert upd_done["steps"][0]["result_data"]["status"] == "done"
        assert note_step["status"] == "completed"
    finally:
        db_mgr.dispose()


def test_ambiguous_timeout_and_crash_recovery_require_reconciliation(tmp_path: Path) -> None:
    """Timeout or interrupted running external writes enter outcome_unknown until reconciled."""

    async def _timeout_ext(args: BaseModel, ctx: ToolExecutionContext) -> ToolHandlerResult:
        del args, ctx
        await asyncio.sleep(0.25)
        return ToolHandlerResult(data={"ok": True})

    timeout_tool = ToolDefinition(
        name="flaky_ext_sync",
        description="External tool simulating timeout ambiguity.",
        input_schema=_ExternalActionInput,
        permission_class="external_write",
        timeout_seconds=0.05,
        owner="test",
        handler=_timeout_ext,
    )
    client, db_mgr = _build_test_client(
        tmp_path,
        external_writes_enabled=True,
        extra_tools=[timeout_tool],
    )
    try:
        plan = client.post(
            "/api/v1/action-plans",
            json={
                "user_request": "Run flaky external step",
                "proposals": [
                    {
                        "action_type": "flaky_ext_sync",
                        "tool_name": "flaky_ext_sync",
                        "target": "calendar:primary",
                        "arguments": {"target_ref": "evt-1", "summary": "Sync"},
                        "expected_effects": "Updates primary calendar.",
                        "account_label": "google:user@example.com",
                    }
                ],
            },
        ).json()
        step = plan["steps"][0]
        client.post(
            f"/api/v1/action-plans/{plan['id']}/steps/{step['id']}/decide",
            json={"decision": "approve", "expected_payload_hash": step["payload_hash"]},
        )
        timed_out = client.post(f"/api/v1/action-plans/{plan['id']}/execute").json()
        assert timed_out["status"] == "outcome_unknown"
        assert timed_out["steps"][0]["status"] == "outcome_unknown"

        blind_retry = client.post(f"/api/v1/action-plans/{plan['id']}/execute")
        assert blind_retry.status_code == 409
        assert blind_retry.json()["code"] == "action_outcome_unknown_reconcile_required"

        reconciled = client.post(
            f"/api/v1/action-plans/{plan['id']}/steps/{step['id']}/reconcile",
            json={
                "resolved_status": "completed",
                "provider_ref": "cal://event-evt-1",
                "note": "Verified on Google Calendar.",
            },
        )
        assert reconciled.status_code == 200
        rec_body = reconciled.json()
        assert rec_body["status"] == "completed"
        assert rec_body["steps"][0]["status"] == "reconciled"
        assert "cal://event-evt-1" in rec_body["steps"][0]["evidence_refs"]

        # Simulate server crash leaving a step in 'running' state
        plan2 = client.post(
            "/api/v1/action-plans",
            json={"user_request": "Create crashed local task"},
        ).json()
        step2_id = UUID(plan2["steps"][0]["id"])
        with db_mgr.session_scope() as session:
            row = session.get(ActionStepRow, step2_id)
            assert row is not None
            row.status = "running"

        rec_scan = client.post("/api/v1/action-plans/recover")
        assert rec_scan.status_code == 200
        assert rec_scan.json()["recovered_steps"] == 1

        after_scan = client.get(f"/api/v1/action-plans/{plan2['id']}").json()
        assert after_scan["status"] == "outcome_unknown"
        assert after_scan["steps"][0]["status"] == "outcome_unknown"

        reconciled_fail = client.post(
            f"/api/v1/action-plans/{plan2['id']}/steps/{step2_id}/reconcile",
            json={"resolved_status": "failed", "note": "Confirmed nothing written."},
        ).json()
        assert reconciled_fail["steps"][0]["status"] == "awaiting_approval"
        assert reconciled_fail["steps"][0]["approval_id"] is None
    finally:
        db_mgr.dispose()


def test_cancel_plan_stops_pending_steps_and_reports_non_rollback(tmp_path: Path) -> None:
    """Cancellation prevents pending steps from running and warns about completed side effects."""
    client, db_mgr = _build_test_client(tmp_path, local_writes_auto_allowed=False)
    try:
        plan = client.post(
            "/api/v1/action-plans",
            json={"user_request": "Create follow up task and save a note"},
        ).json()
        assert len(plan["steps"]) == 2
        step0, step1 = plan["steps"]

        client.post(
            f"/api/v1/action-plans/{plan['id']}/steps/{step0['id']}/decide",
            json={"decision": "approve", "expected_payload_hash": step0["payload_hash"]},
        )
        partial = client.post(
            f"/api/v1/action-plans/{plan['id']}/execute",
            json={"step_id": step0["id"]},
        ).json()
        assert partial["steps"][0]["status"] == "completed"
        assert partial["steps"][1]["status"] == "awaiting_approval"

        cancelled = client.post(
            f"/api/v1/action-plans/{plan['id']}/cancel",
            json={"reason": "Stop after task creation."},
        )
        assert cancelled.status_code == 200
        body = cancelled.json()
        assert body["status"] == "cancelled"
        assert body["cancellation_reason"] == "Stop after task creation."
        assert "Step #1" in (body["rollback_warning"] or "")
        assert body["steps"][0]["status"] == "completed"
        assert body["steps"][1]["status"] == "cancelled"

        exec_blocked = client.post(f"/api/v1/action-plans/{plan['id']}/execute")
        assert exec_blocked.status_code == 409
        assert exec_blocked.json()["code"] == "action_plan_cancelled"
        assert client.get("/api/v1/action-plans/artifacts").json()["total"] == 0
    finally:
        db_mgr.dispose()
