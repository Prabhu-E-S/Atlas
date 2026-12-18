"""Phase 10 tests: GitHub PAT vault, pagination/rate-limits, sync, allow-list, and ProjectAgent."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import httpx
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import inspect, select

from alembic import command
from app.agents import (
    RESEARCH_AGENT_SPEC,
    AgentTaskInput,
    AgentToolInvocation,
    SpecializedAgentRunner,
)
from app.core.config import Settings
from app.database.engine import DatabaseManager
from app.database.models.integrations import IntegrationConnection
from app.database.models.knowledge import SourceRecord
from app.integrations.credentials import CredentialStore, InMemoryCredentialBackend
from app.integrations.github.client import (
    GitHubClient,
    GitHubClientError,
    GitHubRateLimitError,
)
from app.integrations.github.sync import GitHubSyncService
from app.integrations.ollama.client import OllamaClient
from app.main import create_app
from app.services.model_service import ModelService, OllamaModelProvider
from app.workflows.nodes import WorkflowDependencies

BACKEND_DIR = Path(__file__).resolve().parents[1]


def _upgrade_head(db_url: str) -> None:
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    command.upgrade(cfg, "head")


def _downgrade_to(db_url: str, rev: str) -> None:
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    command.downgrade(cfg, rev)


def _offline_model_service(cfg: Settings) -> ModelService:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("offline", request=request)

    client = OllamaClient(
        base_url=cfg.ollama_base_url,
        model=cfg.ollama_model,
        transport=httpx.MockTransport(handler),
    )
    return ModelService(settings=cfg, provider=OllamaModelProvider(client, cfg.ollama_model))


def test_phase10_migration_and_github_schema_readiness(tmp_path: Path) -> None:
    """Migration 0007 creates integration tables cleanly and downgrades cleanly."""
    db_url = f"sqlite+pysqlite:///{(tmp_path / 'gh_mig.db').as_posix()}"
    _upgrade_head(db_url)

    mgr = DatabaseManager(database_url=db_url, allow_sqlite=True)
    try:
        health = mgr.check_health()
        assert health.status == "reachable"
        assert health.github_schema_ready is True
        assert mgr.engine is not None
        insp = inspect(mgr.engine)
        for tbl in (
            "integration_connections",
            "github_repositories",
            "integration_sync_runs",
            "external_object_map",
        ):
            assert insp.has_table(tbl)
    finally:
        mgr.dispose()

    _downgrade_to(db_url, "0006_specialized_agents")
    after = DatabaseManager(database_url=db_url, allow_sqlite=True)
    try:
        assert after.check_health().github_schema_ready is False
    finally:
        after.dispose()


def test_github_client_pagination_errors_rate_limits_and_timeout() -> None:
    """Covers Link pagination, 401/403/404, 429 retry/backoff exhaustion, and timeouts."""
    sleeps: list[float] = []

    async def _fake_sleep(secs: float) -> None:
        sleeps.append(secs)

    calls: dict[str, int] = {"rate": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        assert request.headers["X-GitHub-Api-Version"] == "2022-11-28"
        if path == "/user/repos":
            page = request.url.params.get("page", "1")
            if page == "1":
                return httpx.Response(
                    200,
                    json=[{"id": 1, "full_name": "alice/repo-a"}],
                    headers={"Link": '<https://api.github.com/user/repos?page=2>; rel="next"'},
                )
            return httpx.Response(200, json=[{"id": 2, "full_name": "alice/repo-b"}])
        if path == "/repos/alice/unauth":
            return httpx.Response(401, json={"message": "Bad credentials"})
        if path == "/repos/alice/missing":
            return httpx.Response(404, json={"message": "Not Found"})
        if path == "/repos/alice/forbidden":
            return httpx.Response(403, json={"message": "Resource not accessible by PAT"})
        if path == "/repos/alice/retry-ok":
            calls["rate"] += 1
            if calls["rate"] == 1:
                return httpx.Response(429, headers={"Retry-After": "0.1"})
            return httpx.Response(200, json={"id": 10, "full_name": "alice/retry-ok"})
        if path == "/repos/alice/exhaust":
            return httpx.Response(403, headers={"X-RateLimit-Remaining": "0", "Retry-After": "30"})
        if path == "/repos/alice/timeout":
            raise httpx.ReadTimeout("slow github", request=request)
        return httpx.Response(404)

    transport = httpx.MockTransport(handler)
    client = GitHubClient(token="ghp_test_token_123", transport=transport, sleep_fn=_fake_sleep)

    repos = asyncio.run(client.list_accessible_repos(max_items=10))
    assert [r["full_name"] for r in repos] == ["alice/repo-a", "alice/repo-b"]

    for repo_name, expected_code in (
        ("alice/unauth", "github_unauthorized"),
        ("alice/missing", "github_not_found"),
        ("alice/forbidden", "github_forbidden"),
        ("alice/timeout", "github_timeout"),
    ):
        try:
            asyncio.run(client.get_repository(repo_name))
            raise AssertionError(f"Expected GitHubClientError for {repo_name}")
        except GitHubClientError as exc:
            assert exc.code == expected_code

    ok_repo = asyncio.run(client.get_repository("alice/retry-ok"))
    assert ok_repo["full_name"] == "alice/retry-ok"
    assert sleeps == [0.1]

    try:
        asyncio.run(client.get_repository("alice/exhaust"))
        raise AssertionError("Expected GitHubRateLimitError")
    except GitHubRateLimitError as exc:
        assert exc.code == "github_rate_limited"
        assert exc.retry_after_seconds == 30.0


def test_github_sync_dedup_multi_repo_project_link_allowlist_and_agent(tmp_path: Path) -> None:
    """Tests PAT secrecy, allow-list, hash dedup, harness isolation, & ProjectAgent."""
    db_url = f"sqlite+pysqlite:///{(tmp_path / 'gh_sync.db').as_posix()}"
    _upgrade_head(db_url)
    cfg = Settings(app_env="test", database_url=db_url, data_dir=tmp_path / "data")
    db_mgr = DatabaseManager(database_url=db_url, allow_sqlite=True)

    pr_state: dict[str, Any] = {
        "title": "Implement OAuth check",
        "updated_at": "2026-12-17T11:45:00Z",
    }

    def gh_handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/user":
            return httpx.Response(200, json={"id": 99, "login": "alice"})
        if path == "/user/repos":
            return httpx.Response(
                200,
                json=[
                    {
                        "id": 101,
                        "full_name": "alice/atlas-core",
                        "html_url": "https://github.com/alice/atlas-core",
                        "default_branch": "main",
                        "private": True,
                        "open_issues_count": 2,
                        "pushed_at": "2026-12-17T10:00:00Z",
                    },
                    {
                        "id": 102,
                        "full_name": "alice/atlas-docs",
                        "html_url": "https://github.com/alice/atlas-docs",
                        "default_branch": "main",
                        "private": False,
                        "open_issues_count": 1,
                        "pushed_at": "2026-12-17T11:00:00Z",
                    },
                    {
                        "id": 103,
                        "full_name": "alice/unselected-secret",
                        "html_url": "https://github.com/alice/unselected-secret",
                        "default_branch": "main",
                        "private": True,
                        "open_issues_count": 5,
                        "pushed_at": "2026-12-17T12:00:00Z",
                    },
                ],
            )
        if path == "/repos/alice/atlas-core":
            return httpx.Response(
                200,
                json={
                    "id": 101,
                    "full_name": "alice/atlas-core",
                    "html_url": "https://github.com/alice/atlas-core",
                    "default_branch": "main",
                    "owner": {"login": "alice"},
                    "pushed_at": "2026-12-17T12:00:00Z",
                },
            )
        if path == "/repos/alice/atlas-docs":
            return httpx.Response(
                200,
                json={
                    "id": 102,
                    "full_name": "alice/atlas-docs",
                    "html_url": "https://github.com/alice/atlas-docs",
                    "default_branch": "main",
                    "owner": {"login": "alice"},
                    "pushed_at": "2026-12-17T11:00:00Z",
                },
            )
        if path == "/repos/alice/atlas-core/issues":
            # Includes one PR entry that client must filter out so only issue #1 remains!
            return httpx.Response(
                200,
                json=[
                    {
                        "number": 1,
                        "title": "Fix checkpointer lock on Windows",
                        "state": "open",
                        "user": {"login": "alice"},
                        "labels": [{"name": "bug"}],
                        "body": "Repro details",
                        "html_url": "https://github.com/alice/atlas-core/issues/1",
                        "created_at": "2026-12-17T08:00:00Z",
                        "updated_at": "2026-12-17T11:30:00Z",
                    },
                    {
                        "number": 7,
                        "title": "PR duplicate entry from /issues",
                        "state": "open",
                        "pull_request": {"url": "https://api.github.com/repos/alice/atlas-core/pulls/7"},
                        "html_url": "https://github.com/alice/atlas-core/pull/7",
                        "updated_at": "2026-12-17T11:45:00Z",
                    },
                ],
            )
        if path == "/repos/alice/atlas-docs/issues":
            return httpx.Response(200, json=[])
        if path == "/repos/alice/atlas-core/pulls":
            return httpx.Response(
                200,
                json=[
                    {
                        "number": 7,
                        "title": pr_state["title"],
                        "state": "open",
                        "draft": False,
                        "user": {"login": "alice"},
                        "head": {"ref": "feat/auth"},
                        "base": {"ref": "main"},
                        "labels": [{"name": "security"}],
                        "html_url": "https://github.com/alice/atlas-core/pull/7",
                        "updated_at": pr_state["updated_at"],
                    }
                ],
            )
        if path == "/repos/alice/atlas-docs/pulls":
            return httpx.Response(200, json=[])
        if path == "/repos/alice/atlas-core/commits":
            return httpx.Response(
                200,
                json=[
                    {
                        "sha": "abc1234567890def",
                        "html_url": "https://github.com/alice/atlas-core/commit/abc1234567890def",
                        "author": {"login": "alice"},
                        "commit": {
                            "message": "Wire harness validation\n\nDetails",
                            "author": {"date": "2026-12-17T09:00:00Z"},
                        },
                    }
                ],
            )
        if path == "/repos/alice/atlas-docs/commits":
            return httpx.Response(200, json=[])
        return httpx.Response(404)

    cred_store = CredentialStore(
        data_dir=cfg.data_dir,
        prefer_os_keyring=False,
        backend=InMemoryCredentialBackend(),
    )
    gh_svc = GitHubSyncService(
        settings=cfg,
        db_manager=db_mgr,
        credential_store=cred_store,
        transport=httpx.MockTransport(gh_handler),
    )
    app = create_app(
        cfg,
        model_service=_offline_model_service(cfg),
        db_manager=db_mgr,
        github_sync_service=gh_svc,
    )
    client = TestClient(app)

    try:
        # 1. Connect fine-grained PAT; verify zero secret leakage and unselected defaults
        secret_pat = "github_pat_testing_token_9876"
        conn_res = client.post(
            "/api/v1/integrations/github/connect",
            json={"personal_access_token": secret_pat},
        )
        assert conn_res.status_code == 200
        assert secret_pat not in conn_res.text
        st = conn_res.json()
        assert st["connected"] is True
        assert st["account_label"] == "alice"
        assert st["discovered_repo_count"] == 3
        assert st["selected_repo_count"] == 0

        with db_mgr.session_scope() as session:
            conn_row = session.scalar(select(IntegrationConnection))
            assert conn_row is not None
            assert secret_pat not in json.dumps(conn_row.metadata_json or {})
            assert secret_pat not in (conn_row.credential_ref or "")

        # 2. Map TWO repositories onto ONE local ATLAS Project (many-to-one support)
        proj = client.post("/api/v1/projects", json={"name": "ATLAS Platform"}).json()
        proj_id = proj["id"]
        repos = client.get("/api/v1/integrations/github/repositories").json()["items"]
        repo_map = {r["full_name"]: r["id"] for r in repos}

        sel_res = client.put(
            "/api/v1/integrations/github/repositories/selection",
            json={
                "items": [
                    {
                        "repository_id": repo_map["alice/atlas-core"],
                        "is_selected": True,
                        "linked_project_id": proj_id,
                    },
                    {
                        "repository_id": repo_map["alice/atlas-docs"],
                        "is_selected": True,
                        "linked_project_id": proj_id,
                    },
                ]
            },
        )
        assert sel_res.status_code == 200
        assert sel_res.json()["selected_count"] == 2

        # 3. Attempting to sync an unselected repository fails cleanly with 403
        blocked_sync = client.post(
            "/api/v1/integrations/github/sync",
            json={"repository_ids": [repo_map["alice/unselected-secret"]]},
        )
        assert blocked_sync.status_code == 403
        assert blocked_sync.json()["code"] == "github_repo_not_allowlisted"

        # 4. Run initial sync -> normalizes repo, issue, PR, commit & attaches EvidenceLink
        sync1 = client.post("/api/v1/integrations/github/sync", json={"repository_ids": []})
        assert sync1.status_code == 200
        runs1 = {r["repository_full_name"]: r for r in sync1.json()}
        assert runs1["alice/atlas-core"]["status"] == "completed"
        assert runs1["alice/atlas-core"]["sync_mode"] == "initial"
        assert runs1["alice/atlas-core"]["items_upserted"] == 4  # repo + issue + PR + commit

        with db_mgr.session_scope() as session:
            src_count_after_1 = len(list(session.scalars(select(SourceRecord)).all()))

        # 5. Re-run incremental sync with identical data -> 0 upserts, no duplicate rows
        sync2 = client.post("/api/v1/integrations/github/sync", json={"repository_ids": []})
        assert sync2.status_code == 200
        runs2 = {r["repository_full_name"]: r for r in sync2.json()}
        assert runs2["alice/atlas-core"]["sync_mode"] == "incremental"
        assert runs2["alice/atlas-core"]["items_upserted"] == 0
        assert (
            runs2["alice/atlas-core"]["items_skipped"]
            == runs2["alice/atlas-core"]["items_fetched"]
        )

        with db_mgr.session_scope() as session:
            src_count_after_2 = len(list(session.scalars(select(SourceRecord)).all()))
        assert src_count_after_2 == src_count_after_1

        # 6. Modify PR title & updated_at -> incremental sync updates PR with 0 duplicates
        pr_state["title"] = "Implement OAuth check v2"
        pr_state["updated_at"] = "2026-12-17T12:05:00Z"
        sync3 = client.post(
            "/api/v1/integrations/github/sync",
            json={"repository_ids": [repo_map["alice/atlas-core"]]},
        )
        assert sync3.status_code == 200
        assert sync3.json()[0]["items_upserted"] == 1
        with db_mgr.session_scope() as session:
            assert len(list(session.scalars(select(SourceRecord)).all())) == src_count_after_1

        # 7. Verify Project activity endpoint & harness GitHub tools enforce repo allow-list
        act = client.get(f"/api/v1/integrations/github/projects/{proj_id}/activity").json()
        assert len(act["repositories"]) == 2
        assert any(it["external_id"] == "alice/atlas-core#pr-7" for it in act["recent_items"])

        allowed_tool = client.post(
            "/api/v1/approvals/test-execute",
            json={
                "tool_name": "get_repository_activity",
                "arguments": {"repository": "alice/atlas-core"},
            },
        ).json()
        assert allowed_tool["status"] == "success"
        assert "https://github.com/alice/atlas-core" in allowed_tool["source_refs"]

        denied_tool = client.post(
            "/api/v1/approvals/test-execute",
            json={
                "tool_name": "get_repository_activity",
                "arguments": {"repository": "alice/unselected-secret"},
            },
        ).json()
        assert denied_tool["status"] == "denied"
        assert denied_tool["error_code"] == "github_repo_not_allowlisted"

        # 8. Verify non-Project agent (ResearchAgent) cannot call GitHub tools
        deps = WorkflowDependencies(
            settings=cfg,
            db_manager=db_mgr,
            model_service=app.state.model_service,
            conversation_service=app.state.conversation_service,
            context_service=app.state.context_service,
            retrieval_service=app.state.retrieval_service,
            tool_registry=app.state.tool_registry,
            tool_executor=app.state.tool_execution_service,
        )
        res_out = asyncio.run(
            SpecializedAgentRunner().run(
                spec=RESEARCH_AGENT_SPEC,
                raw_input=AgentTaskInput(
                    query="List GitHub repositories",
                    request_id="req-gh-iso",
                    run_id="run-gh-iso",
                    graph_thread_id="thread-gh-iso",
                    requested_tool_calls=[
                        AgentToolInvocation(tool_name="list_repositories", arguments={})
                    ],
                ),
                deps=deps,
            )
        )
        assert any("agent_tool_not_allowed" in e for e in res_out.errors)

        # 9. ProjectAgent produces an evidence-backed status summary citing synced issue/PR refs
        wf = client.post(
            "/api/v1/workflows/runs",
            json={
                "user_request": "Summarize ATLAS Platform project status and GitHub PRs",
                "delegated_agents": ["project_agent"],
                "stream": False,
            },
        )
        assert wf.status_code == 200
        wf_body = wf.json()
        assert wf_body["status"] == "completed"
        proj_output = wf_body["agent_outputs"][0]
        assert "https://github.com/alice/atlas-core/issues/1" in proj_output["evidence_refs"]
        assert "https://github.com/alice/atlas-core/pull/7" in proj_output["evidence_refs"]
        claims_blob = " ".join(f["claim"] for f in proj_output["findings"])
        assert "alice/atlas-core#issue-1" in claims_blob
        assert "alice/atlas-core#pr-7" in claims_blob

        # 10. Disconnect clears credentials cleanly
        disc = client.post("/api/v1/integrations/github/disconnect").json()
        assert disc["connected"] is False
        assert cred_store.load(provider="github", account="github_pat") is None
    finally:
        app.state.agent_workflow_service.dispose()
        db_mgr.dispose()


def test_classifier_redirects_specialist_tool_picks_to_project_agent(tmp_path: Path) -> None:
    """If the classifier picks a specialist tool with guessed args, route cleanly to its agent."""
    from app.workflows.nodes.intake import classify_request_node

    db_url = f"sqlite+pysqlite:///{(tmp_path / 'gh_cls.db').as_posix()}"
    _upgrade_head(db_url)
    cfg = Settings(app_env="test", database_url=db_url, data_dir=tmp_path / "data")

    captured_prompts: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": "qwen3:4b-instruct"}]})
        if request.url.path == "/api/chat":
            body = json.loads(request.content.decode("utf-8"))
            captured_prompts.append(str(body["messages"][0]["content"]))
            # Simulate an LLM emitting a specialist tool directly with invalid guessed args
            return httpx.Response(
                200,
                json={
                    "message": {
                        "role": "assistant",
                        "content": json.dumps(
                            {
                                "intent": "workspace_read",
                                "selected_agent": "assistant",
                                "delegated_agents": [],
                                "plan_steps": ["Read project status"],
                                "tool_name": "read_project_status",
                                "tool_arguments": {"bad_guessed_param": "atlas"},
                            }
                        ),
                    },
                    "done_reason": "stop",
                    "eval_count": 12,
                },
            )
        return httpx.Response(404)

    client = OllamaClient(
        base_url=cfg.ollama_base_url,
        model=cfg.ollama_model,
        transport=httpx.MockTransport(handler),
    )
    model_svc = ModelService(settings=cfg, provider=OllamaModelProvider(client, cfg.ollama_model))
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
        out = asyncio.run(
            classify_request_node(
                {
                    "request_id": "req-cls-1",
                    "run_id": "run-cls-1",
                    "graph_thread_id": "thread-cls-1",
                    "user_request": "Summarize my project status and open GitHub PRs",
                    "step_count": 1,
                },
                deps,
            )
        )
        assert out["requested_tool_name"] is None
        assert out["requested_tool_args"] == {}
        assert out["delegated_agents"] == ["project_agent"]
        assert "read_project_status" not in (captured_prompts[0] if captured_prompts else "")

        # Also verify get_workspace_overview with guessed args yields to project_agent cleanly
        def overview_hijack_handler(request: httpx.Request) -> httpx.Response:
            if request.url.path == "/api/chat":
                return httpx.Response(
                    200,
                    json={
                        "message": {
                            "role": "assistant",
                            "content": json.dumps(
                                {
                                    "intent": "workspace_read",
                                    "selected_agent": "workspace_reader",
                                    "delegated_agents": [],
                                    "tool_name": "get_workspace_overview",
                                    "tool_arguments": {"invalid_arg": "github"},
                                }
                            ),
                        },
                        "done_reason": "stop",
                    },
                )
            return httpx.Response(404)

        deps.model_service = ModelService(
            settings=cfg,
            provider=OllamaModelProvider(
                OllamaClient(
                    base_url=cfg.ollama_base_url,
                    model=cfg.ollama_model,
                    transport=httpx.MockTransport(overview_hijack_handler),
                ),
                cfg.ollama_model,
            ),
        )
        out2 = asyncio.run(
            classify_request_node(
                {
                    "request_id": "req-cls-2",
                    "run_id": "run-cls-2",
                    "graph_thread_id": "thread-cls-2",
                    "user_request": "Summarize my project status and open GitHub PRs",
                    "step_count": 1,
                },
                deps,
            )
        )
        assert out2["requested_tool_name"] is None
        assert out2["delegated_agents"] == ["project_agent"]
    finally:
        app.state.agent_workflow_service.dispose()
        app.state.db_manager.dispose()
