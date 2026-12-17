"""Phase 09 tests: AgentSpec validation, tool isolation, supervisor limits, and conflicts."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
from alembic.config import Config
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import inspect

from alembic import command
from app.agents import (
    COMMUNICATION_AGENT_SPEC,
    PLANNING_AGENT_SPEC,
    PROJECT_AGENT_SPEC,
    RESEARCH_AGENT_SPEC,
    AgentTaskInput,
    AgentToolInvocation,
    SpecializedAgentRunner,
)
from app.agents.base import load_narrow_agent_context
from app.core.config import Settings
from app.database.engine import DatabaseManager
from app.integrations.ollama.client import OllamaClient
from app.main import create_app
from app.schemas.context import (
    DecisionCreate,
    EvidenceLinkCreate,
    ProjectCreate,
    SourceRecordCreate,
    TaskCreate,
)
from app.services.model_service import ModelService, OllamaModelProvider
from app.workflows.nodes import WorkflowDependencies

BACKEND_DIR = Path(__file__).resolve().parents[1]


def _upgrade_head(db_url: str) -> None:
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    command.upgrade(cfg, "head")


def _downgrade_one(db_url: str, revision: str = "0005_langgraph_workflows") -> None:
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    command.downgrade(cfg, revision)


def _offline_model_service(cfg: Settings) -> ModelService:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("offline for deterministic specialist synthesis", request=request)

    client = OllamaClient(
        base_url=cfg.ollama_base_url,
        model=cfg.ollama_model,
        transport=httpx.MockTransport(handler),
    )
    return ModelService(settings=cfg, provider=OllamaModelProvider(client, cfg.ollama_model))


def _sequential_checking_model_service(cfg: Settings) -> tuple[ModelService, dict[str, int]]:
    tracker = {"active": 0, "max_concurrent": 0, "calls": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": "qwen3:4b-instruct"}]})
        if request.url.path == "/api/chat":
            tracker["active"] += 1
            tracker["calls"] += 1
            tracker["max_concurrent"] = max(tracker["max_concurrent"], tracker["active"])
            try:
                body = json.loads(request.content.decode("utf-8"))
                sys_prompt = str(body["messages"][0]["content"])
                if "Classify the user request" in sys_prompt:
                    payload = {
                        "intent": "multi_agent_synthesis",
                        "selected_agent": "supervisor",
                        "delegated_agents": ["project_agent", "research_agent", "planning_agent"],
                        "plan_steps": [
                            "Delegate to project_agent, research_agent, planning_agent",
                            "Aggregate provenance",
                        ],
                        "tool_name": None,
                        "tool_arguments": {},
                    }
                    content = json.dumps(payload)
                elif "UNTRUSTED DATA" in sys_prompt:
                    # Force deterministic fallback inside runner or return structured response
                    content = "not-json-trigger-deterministic-synthesis"
                else:
                    content = "Synthesized locally across specialists [atlas://projects]."
                return httpx.Response(
                    200,
                    json={
                        "message": {"role": "assistant", "content": content},
                        "done_reason": "stop",
                        "eval_count": 15,
                    },
                )
            finally:
                tracker["active"] -= 1
        return httpx.Response(404)

    client = OllamaClient(
        base_url=cfg.ollama_base_url,
        model=cfg.ollama_model,
        transport=httpx.MockTransport(handler),
    )
    return (
        ModelService(settings=cfg, provider=OllamaModelProvider(client, cfg.ollama_model)),
        tracker,
    )


def test_phase09_migration_and_agents_schema_readiness(tmp_path: Path) -> None:
    """Migration 0006 extends agent_runs cleanly and downgrades cleanly."""
    db_url = f"sqlite+pysqlite:///{(tmp_path / 'agents_mig.db').as_posix()}"
    _upgrade_head(db_url)

    mgr = DatabaseManager(database_url=db_url, allow_sqlite=True)
    try:
        health = mgr.check_health()
        assert health.status == "reachable"
        assert health.workflows_schema_ready is True
        assert health.agents_schema_ready is True
        assert mgr.engine is not None
        cols = {c["name"] for c in inspect(mgr.engine).get_columns("agent_runs")}
        assert {"delegated_agents", "agent_outputs", "disagreements"} <= cols
    finally:
        mgr.dispose()

    _downgrade_one(db_url, "0005_langgraph_workflows")
    after = DatabaseManager(database_url=db_url, allow_sqlite=True)
    try:
        health_after = after.check_health()
        assert health_after.workflows_schema_ready is True
        assert health_after.agents_schema_ready is False
    finally:
        after.dispose()


def test_agent_input_validation_and_strict_tool_allow_list_isolation(tmp_path: Path) -> None:
    """Rejects malformed inputs and enforces strict per-agent tool allow-lists."""
    import asyncio

    # 1. Malformed AgentTaskInput rejection
    try:
        AgentTaskInput.model_validate(
            {
                "query": "",
                "request_id": "r1",
                "run_id": "run1",
                "graph_thread_id": "t1",
                "unexpected_field": "bad",
            }
        )
        raise AssertionError("Expected ValidationError for malformed AgentTaskInput")
    except ValidationError:
        pass

    db_url = f"sqlite+pysqlite:///{(tmp_path / 'isolation.db').as_posix()}"
    _upgrade_head(db_url)
    cfg = Settings(app_env="test", database_url=db_url, data_dir=tmp_path / "data")
    model_svc = _offline_model_service(cfg)
    app = create_app(cfg, model_service=model_svc)

    try:
        deps = WorkflowDependencies(
            settings=cfg,
            db_manager=app.state.db_manager,
            model_service=model_svc,
            conversation_service=app.state.conversation_service,
            context_service=app.state.context_service,
            retrieval_service=app.state.retrieval_service,
            tool_registry=app.state.tool_registry,
            tool_executor=app.state.tool_execution_service,
        )
        runner = SpecializedAgentRunner()

        disallowed_matrix = [
            (PROJECT_AGENT_SPEC, "search_research_documents", {"query": "secrets"}),
            (PROJECT_AGENT_SPEC, "read_communication_records", {"query": "mail"}),
            (RESEARCH_AGENT_SPEC, "read_project_status", {"query": "alpha"}),
            (RESEARCH_AGENT_SPEC, "query_planning_schedule", {"window_days": 7}),
            (PLANNING_AGENT_SPEC, "read_communication_records", {"query": "inbox"}),
            (PLANNING_AGENT_SPEC, "search_research_documents", {"query": "spec"}),
            (COMMUNICATION_AGENT_SPEC, "read_project_status", {"query": "repo"}),
            (COMMUNICATION_AGENT_SPEC, "query_planning_schedule", {"window_days": 7}),
        ]

        for spec, forbidden_tool, args in disallowed_matrix:
            task = AgentTaskInput(
                query="Check isolated domain",
                request_id="req-iso",
                run_id="run-iso",
                graph_thread_id="thread-iso",
                requested_tool_calls=[
                    AgentToolInvocation(tool_name=forbidden_tool, arguments=args)
                ],
            )
            out = asyncio.run(runner.run(spec=spec, raw_input=task, deps=deps))
            assert out.agent_name == spec.name
            assert out.tools_used == []
            assert any("agent_tool_not_allowed" in err for err in out.errors)
    finally:
        app.state.agent_workflow_service.dispose()
        app.state.db_manager.dispose()


def test_narrow_context_isolation_filters_unrelated_sources(tmp_path: Path) -> None:
    """CommunicationAgent receives communication sources while excluding unrelated docs/GitHub."""
    db_url = f"sqlite+pysqlite:///{(tmp_path / 'narrow_ctx.db').as_posix()}"
    _upgrade_head(db_url)
    cfg = Settings(app_env="test", database_url=db_url, data_dir=tmp_path / "data")
    app = create_app(cfg, model_service=_offline_model_service(cfg))
    ctx_svc = app.state.context_service

    try:
        proj = ctx_svc.create_project(ProjectCreate(name="ATLAS Core", status="active"))
        gh_src = ctx_svc.create_or_update_source_record(
            SourceRecordCreate(
                source_type="github_pr",
                external_id="pr-42",
                title="GitHub PR 42 ATLAS Core",
                uri="github://org/atlas/pull/42",
            )
        )
        mail_src = ctx_svc.create_or_update_source_record(
            SourceRecordCreate(
                source_type="email",
                external_id="mail-9",
                title="ATLAS Core launch email note",
                uri="email://inbox/mail-9",
                metadata={"summary": "Confirm ATLAS Core review"},
            )
        )
        dec = ctx_svc.create_decision(
            DecisionCreate(
                title="ATLAS Core release gate",
                decision_text="Gate release on security checks",
                decided_at=datetime.now(UTC),
                project_id=proj.id,
            )
        )
        ctx_svc.attach_evidence(
            EvidenceLinkCreate(
                record_type="project",
                record_id=proj.id,
                source_record_id=gh_src.id,
            )
        )
        ctx_svc.attach_evidence(
            EvidenceLinkCreate(
                record_type="decision",
                record_id=dec.id,
                source_record_id=mail_src.id,
            )
        )

        deps = WorkflowDependencies(
            settings=cfg,
            db_manager=app.state.db_manager,
            model_service=app.state.model_service,
            conversation_service=app.state.conversation_service,
            context_service=ctx_svc,
            retrieval_service=app.state.retrieval_service,
            tool_registry=app.state.tool_registry,
            tool_executor=app.state.tool_execution_service,
        )
        task_in = AgentTaskInput(
            query="ATLAS Core",
            request_id="req-scope",
            run_id="run-scope",
            graph_thread_id="thread-scope",
        )

        comm_ctx = load_narrow_agent_context(COMMUNICATION_AGENT_SPEC, task_in, deps)
        comm_types = {e["entity_type"] for e in comm_ctx["entities"]}
        comm_sources = {ev["source_type"] for ev in comm_ctx["evidence"]}
        assert "project" not in comm_types
        assert "github_pr" not in comm_sources
        assert "email" in comm_sources

        proj_ctx = load_narrow_agent_context(PROJECT_AGENT_SPEC, task_in, deps)
        proj_sources = {ev["source_type"] for ev in proj_ctx["evidence"]}
        assert "email" not in proj_sources
        assert "github_pr" in proj_sources
    finally:
        app.state.agent_workflow_service.dispose()
        app.state.db_manager.dispose()


def test_supervisor_enforces_delegation_limits_and_sequential_multi_agent(tmp_path: Path) -> None:
    """Supervisor caps delegated agents, enforces depth limits, and runs sequentially."""
    db_url = f"sqlite+pysqlite:///{(tmp_path / 'supervisor.db').as_posix()}"
    _upgrade_head(db_url)
    cfg = Settings(
        app_env="test",
        database_url=db_url,
        data_dir=tmp_path / "data",
        workflow_max_delegated_agents=2,
        workflow_max_delegation_depth=1,
    )
    model_svc, tracker = _sequential_checking_model_service(cfg)
    app = create_app(cfg, model_service=model_svc)
    client = TestClient(app)

    try:
        # Seed a project, task, and research document
        ctx_svc = app.state.context_service
        proj = ctx_svc.create_project(ProjectCreate(name="Phoenix Migration", status="active"))
        ctx_svc.create_task(
            TaskCreate(
                title="Audit PostgreSQL indexes",
                status="in_progress",
                priority="high",
                project_id=proj.id,
                due_at=datetime.now(UTC) + timedelta(days=2),
            )
        )
        upload = client.post(
            "/api/v1/documents/upload",
            data={"title": "Phoenix Security Notes", "project_id": str(proj.id)},
            files={
                "file": (
                    "phoenix.md",
                    (
                        b"# Phoenix Security\n"
                        b"PostgreSQL indexes require vacuum verification before launch.\n"
                    ),
                    "text/markdown",
                )
            },
        )
        assert upload.status_code == 201

        # 1. Requesting 4 specialists gets capped to workflow_max_delegated_agents=2
        res = client.post(
            "/api/v1/workflows/runs",
            json={
                "user_request": (
                    "Review Phoenix Migration blockers and prioritize tasks with docs"
                ),
                "delegated_agents": [
                    "project_agent",
                    "research_agent",
                    "planning_agent",
                    "communication_agent",
                ],
                "stream": False,
            },
        )
        assert res.status_code == 200
        run = res.json()
        assert run["status"] == "completed"
        assert run["delegated_agents"] == ["project_agent", "research_agent"]
        assert len(run["agent_outputs"]) == 2
        assert tracker["max_concurrent"] <= 1

        # Collect evidence refs across the two sequential agents
        all_refs = [ref for out in run["agent_outputs"] for ref in out.get("evidence_refs", [])]
        assert any(r.startswith("atlas://projects/") for r in all_refs)
        assert any(r.startswith("atlas://documents/") for r in all_refs)

        # 2. Direct graph depth violation fails cleanly via handle_failure
        import asyncio

        from app.workflows.supervisor import supervisor_step_node

        deps = WorkflowDependencies(
            settings=cfg,
            db_manager=app.state.db_manager,
            model_service=model_svc,
            conversation_service=app.state.conversation_service,
            context_service=ctx_svc,
            retrieval_service=app.state.retrieval_service,
            tool_registry=app.state.tool_registry,
            tool_executor=app.state.tool_execution_service,
        )
        over_depth = asyncio.run(
            supervisor_step_node(
                {
                    "request_id": "req-depth",
                    "run_id": "run-depth",
                    "graph_thread_id": "t-depth",
                    "user_request": "Recursive test",
                    "delegated_agents": ["project_agent"],
                    "delegated_agent_index": 0,
                    "delegation_depth": 2,
                    "step_count": 1,
                    "max_steps": 12,
                },
                deps,
            )
        )
        assert over_depth["status"] == "failed"
        assert over_depth["error_code"] == "delegation_depth_exceeded"
    finally:
        app.state.agent_workflow_service.dispose()
        app.state.db_manager.dispose()


def test_disagreement_surfacing_preserves_unresolved_conflicts(tmp_path: Path) -> None:
    """Conflicting claims across agents produce explicit unresolved disagreements with both refs."""
    db_url = f"sqlite+pysqlite:///{(tmp_path / 'conflict.db').as_posix()}"
    _upgrade_head(db_url)
    cfg = Settings(app_env="test", database_url=db_url, data_dir=tmp_path / "data")
    app = create_app(cfg, model_service=_offline_model_service(cfg))
    client = TestClient(app)

    try:
        ctx_svc = app.state.context_service
        ctx_svc.create_project(
            ProjectCreate(
                name="Orbit Launch",
                status="active",
                target_date=datetime(2026, 12, 20, tzinfo=UTC).date(),
            )
        )
        ctx_svc.create_or_update_source_record(
            SourceRecordCreate(
                source_type="email",
                external_id="msg-delay-1",
                title="Vendor update: Orbit Launch",
                uri="email://vendor/msg-delay-1",
                metadata={
                    "stance": "delayed",
                    "summary": "Hardware shipment delayed; new launch estimate is 2026-12-29.",
                },
            )
        )

        res = client.post(
            "/api/v1/workflows/runs",
            json={
                "user_request": "Check Orbit Launch status and vendor email timeline",
                "delegated_agents": ["project_agent", "communication_agent"],
                "stream": False,
            },
        )
        assert res.status_code == 200
        run = res.json()
        assert run["status"] == "completed"
        assert len(run["agent_outputs"]) == 2
        assert len(run["disagreements"]) >= 1
        disagreement = run["disagreements"][0]
        assert disagreement["resolution_status"] == "unresolved"

        position_agents = {pos["agent_name"] for pos in disagreement["positions"]}
        assert position_agents == {"project_agent", "communication_agent"}
        pos_refs = [
            ref for pos in disagreement["positions"] for ref in pos.get("evidence_refs", [])
        ]
        assert any(ref.startswith("atlas://projects/") for ref in pos_refs)
        assert "email://vendor/msg-delay-1" in pos_refs
        assert "UNRESOLVED DISAGREEMENTS" in (run["final_response"] or "")
    finally:
        app.state.agent_workflow_service.dispose()
        app.state.db_manager.dispose()
