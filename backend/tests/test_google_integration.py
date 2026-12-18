"""Phase 11 tests: read-only Google OAuth PKCE, Gmail/Calendar sync, proposals & tools."""

from __future__ import annotations

import base64
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse
from uuid import UUID

import httpx
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import inspect, select

from alembic import command
from app.core.config import Settings
from app.database.engine import DatabaseManager
from app.database.models.evidence import EvidenceLink
from app.database.models.integrations import (
    ExternalObjectMap,
    IntegrationConnection,
    IntegrationSyncRun,
    ProposedTask,
)
from app.database.models.knowledge import SourceRecord, Task
from app.database.models.runtime import AuditEvent
from app.harness.definitions import ToolExecutionContext
from app.integrations.calendar.sync import GoogleCalendarSyncService
from app.integrations.credentials import CredentialStore, InMemoryCredentialBackend
from app.integrations.gmail.sync import GmailSyncService
from app.integrations.google.oauth import GoogleOAuthService
from app.main import create_app
from app.services.action_extraction import ActionExtractionService
from app.services.model_service import ModelService


def _b64url(text: str) -> str:
    return base64.urlsafe_b64encode(text.encode("utf-8")).decode("ascii").rstrip("=")


def _alembic_config(db_url: str) -> Config:
    backend_dir = Path(__file__).resolve().parents[1]
    cfg = Config(str(backend_dir / "alembic.ini"))
    cfg.set_main_option("script_location", str(backend_dir / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    return cfg


def test_phase11_migration_0008_roundtrip_and_google_schema_health(tmp_path: Path) -> None:
    """Migration 0008 adds proposed_tasks & CalendarEvent sync fields with clean downgrade."""
    db_path = tmp_path / "phase11_mig.sqlite3"
    db_url = f"sqlite:///{db_path.as_posix()}"
    cfg = _alembic_config(db_url)

    command.upgrade(cfg, "head")
    db_mgr = DatabaseManager(database_url=db_url, allow_sqlite=True)
    try:
        health = db_mgr.check_health()
        assert health.status == "reachable"
        assert health.google_schema_ready is True

        assert db_mgr.engine is not None
        inspector = inspect(db_mgr.engine)
        tables = set(inspector.get_table_names())
        assert "proposed_tasks" in tables
        cal_cols = {c["name"] for c in inspector.get_columns("calendar_events")}
        assert {"location", "html_url", "recurrence_rule", "status"} <= cal_cols
    finally:
        db_mgr.dispose()

    command.downgrade(cfg, "0007_github_integration")
    db_after = DatabaseManager(database_url=db_url, allow_sqlite=True)
    try:
        assert db_after.check_health().google_schema_ready is False
    finally:
        db_after.dispose()

    command.upgrade(cfg, "head")


def _setup_google_app(
    tmp_path: Path,
    transport: httpx.AsyncBaseTransport | None = None,
) -> tuple[TestClient, Any, InMemoryCredentialBackend]:
    db_path = tmp_path / "google_test.sqlite3"
    db_url = f"sqlite:///{db_path.as_posix()}"
    command.upgrade(_alembic_config(db_url), "head")

    settings = Settings(
        app_env="test",
        database_url=db_url,
        data_dir=tmp_path / "data",
        google_oauth_auth_url="https://accounts.google.com/o/oauth2/v2/auth",
        google_oauth_token_url="https://oauth2.googleapis.com/token",
        google_oauth_revoke_url="https://oauth2.googleapis.com/revoke",
        google_api_base_url="https://www.googleapis.com",
    )
    db_mgr = DatabaseManager(database_url=db_url, allow_sqlite=True)
    backend = InMemoryCredentialBackend()
    creds = CredentialStore(
        data_dir=settings.data_dir,
        prefer_os_keyring=False,
        backend=backend,
    )
    oauth = GoogleOAuthService(
        settings=settings,
        db_manager=db_mgr,
        credential_store=creds,
        transport=transport,
    )
    actions = ActionExtractionService(db_manager=db_mgr)
    gmail = GmailSyncService(
        settings=settings,
        db_manager=db_mgr,
        oauth_service=oauth,
        action_service=actions,
        transport=transport,
    )
    calendar = GoogleCalendarSyncService(
        settings=settings,
        db_manager=db_mgr,
        oauth_service=oauth,
        transport=transport,
    )
    app = create_app(
        settings=settings,
        model_service=ModelService.from_settings(settings),
        db_manager=db_mgr,
        google_oauth_service=oauth,
        gmail_sync_service=gmail,
        google_calendar_sync_service=calendar,
        action_extraction_service=actions,
    )
    return TestClient(app), app, backend


def test_google_readonly_scope_audit_and_no_mutation_endpoints(tmp_path: Path) -> None:
    """Reject write/send/modify scopes and guarantee zero send/write Google routes."""
    client, app, backend = _setup_google_app(tmp_path)
    try:
        # 1. OpenAPI route audit: no send email / create event mutation routes exist.
        google_routes = [
            (r.path, getattr(r, "methods", set()))
            for r in app.routes
            if getattr(r, "path", "").startswith("/api/v1/integrations/google")
        ]
        paths = {p for p, _ in google_routes}
        assert not any("send" in p or "draft" in p or "delete" in p for p in paths)

        # 2. Save OAuth client & verify secret is ONLY in credential vault.
        cfg_res = client.post(
            "/api/v1/integrations/google/config",
            json={
                "client_id": "test-client-123456.apps.googleusercontent.com",
                "client_secret": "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ked",
            },
        )
        assert cfg_res.status_code == 200
        cfg_json = cfg_res.json()
        assert cfg_json["client_configured"] is True
        assert "GOCSPX" not in json.dumps(cfg_json)

        # 3. Non-loopback redirect_uri rejected.
        bad_redir = client.post(
            "/api/v1/integrations/google/config",
            json={
                "client_id": "test-client-123456.apps.googleusercontent.com",
                "redirect_uri": "https://evil.example.com/oauth",
            },
        )
        assert bad_redir.status_code == 400
        assert bad_redir.json()["code"] == "google_redirect_uri_invalid"

        # 4. Forbidden write scopes rejected with 403.
        for bad_scope in (
            "https://www.googleapis.com/auth/gmail.send",
            "https://www.googleapis.com/auth/gmail.modify",
            "https://mail.google.com/",
            "https://www.googleapis.com/auth/calendar",
            "https://www.googleapis.com/auth/calendar.events",
        ):
            res = client.post(
                "/api/v1/integrations/google/oauth/start",
                json={"scopes": [bad_scope]},
            )
            assert res.status_code == 403
            assert res.json()["code"] == "google_scope_forbidden"

        assert "google_oauth_tokens" not in str(backend._items)
    finally:
        app.state.db_manager.dispose()


def test_google_oauth_pkce_refresh_invalid_grant_and_disconnect(tmp_path: Path) -> None:
    """Verify PKCE S256 OAuth flow, token refresh, invalid_grant 7-day expiry, and disconnect."""
    state_box = {"refresh_calls": 0, "revoked_mode": False, "revoke_called": False}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "oauth2.googleapis.com" and request.url.path == "/token":
            body = parse_qs(request.content.decode("utf-8"))
            grant = body.get("grant_type", [""])[0]
            if grant == "authorization_code":
                assert len(body.get("code_verifier", [""])[0]) >= 43
                return httpx.Response(
                    200,
                    json={
                        "access_token": "ya29.initial_tok_1234",
                        "refresh_token": "1//refresh_tok_9876",
                        "expires_in": 60,
                        "scope": (
                            "https://www.googleapis.com/auth/gmail.readonly "
                            "https://www.googleapis.com/auth/calendar.readonly "
                            "https://www.googleapis.com/auth/userinfo.email openid"
                        ),
                    },
                )
            if grant == "refresh_token":
                state_box["refresh_calls"] += 1
                if state_box["revoked_mode"]:
                    return httpx.Response(
                        400,
                        json={
                            "error": "invalid_grant",
                            "error_description": "Token has been expired or revoked.",
                        },
                    )
                return httpx.Response(
                    200,
                    json={
                        "access_token": "ya29.refreshed_tok_5555",
                        "expires_in": 3600,
                    },
                )
        if request.url.host == "oauth2.googleapis.com" and request.url.path == "/revoke":
            state_box["revoke_called"] = True
            return httpx.Response(200, json={})
        if request.url.path == "/oauth2/v2/userinfo":
            return httpx.Response(200, json={"email": "alice@example.com"})
        return httpx.Response(404)

    client, app, backend = _setup_google_app(tmp_path, httpx.MockTransport(handler))
    try:
        client.post(
            "/api/v1/integrations/google/config",
            json={
                "client_id": "test-client-123456.apps.googleusercontent.com",
                "client_secret": "GOCSPX-secret-9999",
            },
        )
        start = client.post("/api/v1/integrations/google/oauth/start", json={})
        assert start.status_code == 200
        start_body = start.json()
        parsed_q = parse_qs(urlparse(start_body["authorization_url"]).query)
        assert parsed_q["code_challenge_method"] == ["S256"]
        assert "code_verifier" not in start.text

        # Bad state rejected.
        bad_cb = client.post(
            "/api/v1/integrations/google/oauth/callback",
            json={"code": "c12345", "state": "wrong_state_value"},
        )
        assert bad_cb.status_code == 400

        # Valid PKCE exchange.
        ok_cb = client.post(
            "/api/v1/integrations/google/oauth/callback",
            json={"code": "auth_code_ok", "state": start_body["state"]},
        )
        assert ok_cb.status_code == 200
        st_data = ok_cb.json()
        assert st_data["connected"] is True
        assert st_data["account_email"] == "alice@example.com"
        assert "ya29.initial" not in json.dumps(st_data)
        assert "1//refresh" not in json.dumps(st_data)

        # Ensure DB IntegrationConnection holds only masked credential_ref, never raw token.
        with app.state.db_manager.session_scope() as session:
            conn = session.scalar(
                select(IntegrationConnection).where(IntegrationConnection.provider == "google")
            )
            assert conn is not None
            assert "ya29." not in str(conn.metadata_json)
            assert "1//refresh" not in str(conn.credential_ref)

        # Automatic refresh when expiry is within 60s window.
        import asyncio

        refreshed_tok = asyncio.run(app.state.google_oauth_service.get_valid_access_token())
        assert refreshed_tok == "ya29.refreshed_tok_5555"
        assert state_box["refresh_calls"] == 1

        # Simulate Testing-mode 7-day revocation -> invalid_grant marks status='error'.
        state_box["revoked_mode"] = True
        try:
            asyncio.run(
                app.state.google_oauth_service.get_valid_access_token(force_refresh=True)
            )
            raise AssertionError("Expected revoked token failure")
        except Exception as exc:
            assert getattr(exc, "code", None) == "google_token_revoked"

        err_status = client.get("/api/v1/integrations/google/status").json()
        assert err_status["status"] == "error"
        assert "7 days" in (err_status["last_error"] or "")

        # Disconnect revokes & wipes tokens cleanly.
        disc = client.post("/api/v1/integrations/google/disconnect", json={})
        assert disc.status_code == 200
        assert disc.json()["connected"] is False
        assert state_box["revoke_called"] is True
        assert app.state.google_oauth_service._load_tokens() is None
    finally:
        app.state.db_manager.dispose()


def _seed_connected_google(app: Any) -> None:
    """Save client config & valid read-only tokens into test CredentialStore cleanly."""
    oauth: GoogleOAuthService = app.state.google_oauth_service
    oauth.save_client_config(
        client_id="test-client-123456.apps.googleusercontent.com",
        client_secret="GOCSPX-secret-9999",
    )
    from app.integrations.google.oauth import GOOGLE_READONLY_SCOPES, GoogleTokenBundle

    bundle = GoogleTokenBundle(
        access_token="ya29.valid_access_token",
        refresh_token="1//valid_refresh_token",
        expires_at=datetime.now(UTC) + timedelta(hours=1),
        scopes=list(GOOGLE_READONLY_SCOPES),
        account_email="alice@example.com",
    )
    ref = oauth._save_tokens(bundle)
    oauth._upsert_connection(
        status_value="connected",
        account_label="alice@example.com",
        credential_ref=ref,
        scopes=bundle.scopes,
        last_validated_at=datetime.now(UTC),
        last_error=None,
    )


def test_gmail_sync_dedup_history_reset_proposal_and_confirmation(tmp_path: Path) -> None:
    """Test Gmail sync, dedup, historyId 404 fallback, rate limits, and task confirmation."""
    mode = {"phase": "initial"}

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/gmail/v1/users/me/profile":
            return httpx.Response(
                200,
                json={"emailAddress": "alice@example.com", "historyId": "100"},
            )
        if path == "/gmail/v1/users/me/messages":
            if mode["phase"] == "rate_limit":
                return httpx.Response(
                    429,
                    headers={"Retry-After": "30"},
                    json={"error": {"message": "Rate limit exceeded"}},
                )
            return httpx.Response(200, json={"messages": [{"id": "m1"}, {"id": "m2"}]})
        if path == "/gmail/v1/users/me/history":
            if mode["phase"] == "expired_history":
                return httpx.Response(
                    404,
                    json={"error": {"message": "Requested entity not found"}},
                )
            return httpx.Response(
                200,
                json={
                    "historyId": "105",
                    "history": [{"messagesAdded": [{"message": {"id": "m3"}}]}],
                },
            )
        if path == "/gmail/v1/users/me/messages/m1":
            return httpx.Response(
                200,
                json={
                    "id": "m1",
                    "threadId": "t1",
                    "historyId": "100",
                    "labelIds": ["INBOX", "UNREAD"],
                    "snippet": "Please review Phoenix launch checklist.",
                    "payload": {
                        "headers": [
                            {"name": "Subject", "value": "Phoenix Launch Sign-Off"},
                            {"name": "From", "value": "pm@example.com"},
                            {"name": "To", "value": "alice@example.com"},
                            {"name": "Date", "value": "Thu, 18 Dec 2026 09:00:00 +0000"},
                        ],
                        "parts": [
                            {
                                "mimeType": "text/plain",
                                "body": {
                                    "data": _b64url(
                                        "Hi team, please review Phoenix launch checklist "
                                        "by 2026-12-25."
                                    )
                                },
                            },
                            {"filename": "checklist.pdf", "body": {"attachmentId": "att-1"}},
                        ],
                    },
                },
            )
        if path == "/gmail/v1/users/me/messages/m2":
            return httpx.Response(
                200,
                json={
                    "id": "m2",
                    "threadId": "t2",
                    "historyId": "100",
                    "labelIds": ["INBOX"],
                    "snippet": "Weekly coffee newsletter.",
                    "payload": {
                        "headers": [
                            {"name": "Subject", "value": "Newsletter Digest"},
                            {"name": "From", "value": "news@example.com"},
                        ],
                        "body": {"data": _b64url("Just sharing industry news this week.")},
                    },
                },
            )
        if path == "/gmail/v1/users/me/messages/m3":
            return httpx.Response(
                200,
                json={
                    "id": "m3",
                    "threadId": "t3",
                    "historyId": "105",
                    "labelIds": ["INBOX", "UNREAD"],
                    "snippet": "Action required: approve Phoenix budget.",
                    "payload": {
                        "headers": [
                            {"name": "Subject", "value": "Budget Urgent"},
                            {"name": "From", "value": "cfo@example.com"},
                        ],
                        "body": {"data": _b64url("Action required: approve budget ASAP.")},
                    },
                },
            )
        return httpx.Response(404)

    client, app, _ = _setup_google_app(tmp_path, httpx.MockTransport(handler))
    try:
        _seed_connected_google(app)
        proj = client.post(
            "/api/v1/projects",
            json={"name": "Phoenix", "description": "Product launch workspace"},
        ).json()

        # 1. Initial Gmail sync creates 2 SourceRecords + 1 ProposedTask, 0 Tasks!
        res1 = client.post(
            "/api/v1/integrations/google/sync",
            json={"sync_gmail": True, "sync_calendar": False},
        )
        assert res1.status_code == 200
        body1 = res1.json()
        assert body1["runs"][0]["sync_mode"] == "initial"
        assert body1["runs"][0]["items_upserted"] == 2
        assert body1["proposed_tasks_created"] == 1

        with app.state.db_manager.session_scope() as session:
            assert len(list(session.scalars(select(Task)).all())) == 0
            proposals = list(session.scalars(select(ProposedTask)).all())
            assert len(proposals) == 1
            prop_id = str(proposals[0].id)
            assert proposals[0].status == "pending"
            assert proposals[0].suggested_project_id == UUID(proj["id"])
            assert "Phoenix" in (proposals[0].match_reason or "")
            assert proposals[0].suggested_due_at is not None

        # 2. Incremental sync picks up m3 via historyId without duplicating m1/m2.
        res2 = client.post(
            "/api/v1/integrations/google/sync",
            json={"sync_gmail": True, "sync_calendar": False},
        )
        assert res2.status_code == 200
        assert res2.json()["runs"][0]["sync_mode"] == "incremental"
        assert res2.json()["runs"][0]["items_upserted"] == 1

        # 3. Expired historyId (404) falls back cleanly to initial_fallback & skips unchanged items.
        mode["phase"] = "expired_history"
        res3 = client.post(
            "/api/v1/integrations/google/sync",
            json={"sync_gmail": True, "sync_calendar": False},
        )
        assert res3.status_code == 200
        b3 = res3.json()
        assert b3["runs"][0]["sync_mode"] == "initial_fallback"
        assert b3["runs"][0]["items_skipped"] == 2
        assert any("historyId expired" in w for w in b3["warnings"])

        # 4. Rate limit returns 429 cleanly and records rate_limited SyncRun.
        mode["phase"] = "rate_limit"
        res4 = client.post(
            "/api/v1/integrations/google/sync",
            json={"sync_gmail": True, "sync_calendar": False, "full_resync": True},
        )
        assert res4.status_code == 429
        with app.state.db_manager.session_scope() as session:
            runs = list(session.scalars(select(IntegrationSyncRun)).all())
            assert any(r.status == "rate_limited" for r in runs)

        # 5. Confirm ProposedTask creates canonical Task(status='todo') + EvidenceLink + AuditEvent.
        conf = client.post(f"/api/v1/integrations/google/proposed-tasks/{prop_id}/confirm", json={})
        assert conf.status_code == 200
        conf_data = conf.json()
        assert conf_data["status"] == "confirmed"
        assert conf_data["confirmed_task_id"] is not None

        with app.state.db_manager.session_scope() as session:
            tasks = list(session.scalars(select(Task)).all())
            assert len(tasks) == 1
            assert tasks[0].status == "todo"
            assert tasks[0].project_id == UUID(proj["id"])
            ev_links = list(session.scalars(select(EvidenceLink)).all())
            assert len(ev_links) == 1
            assert ev_links[0].record_id == tasks[0].id
            audits = list(session.scalars(select(AuditEvent)).all())
            assert any(a.event_type == "proposed_task.confirmed" for a in audits)

        # 6. Dismiss second proposal (from m3) + explicit email->project linking.
        pending = client.get(
            "/api/v1/integrations/google/proposed-tasks?status_filter=pending"
        ).json()
        assert pending["pending_count"] == 1
        dism = client.post(
            f"/api/v1/integrations/google/proposed-tasks/{pending['items'][0]['id']}/dismiss"
        )
        assert dism.status_code == 200
        assert dism.json()["status"] == "dismissed"

        msgs = client.get("/api/v1/integrations/google/messages").json()
        src_id = msgs["items"][0]["source_record_id"]
        linked = client.put(
            f"/api/v1/integrations/google/messages/{src_id}/project",
            json={"project_id": proj["id"]},
        )
        assert linked.status_code == 200
        assert linked.json()["linked_project_id"] == proj["id"]
    finally:
        app.state.db_manager.dispose()


def test_gmail_primary_inbox_filtering_and_deletion_pruning(tmp_path: Path) -> None:
    """Sync excludes Promotions/Updates and prunes deleted, trashed, or archived mail cleanly."""
    queries_seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/gmail/v1/users/me/profile":
            return httpx.Response(
                200,
                json={"emailAddress": "alice@example.com", "historyId": "200"},
            )
        if path == "/gmail/v1/users/me/messages":
            qs = parse_qs(request.url.query.decode("utf-8"))
            queries_seen.extend(qs.get("q", []))
            return httpx.Response(
                200,
                json={"messages": [{"id": "prim-1"}, {"id": "prim-2"}, {"id": "promo-stray"}]},
            )
        if path == "/gmail/v1/users/me/history":
            return httpx.Response(
                200,
                json={
                    "historyId": "220",
                    "history": [
                        {
                            "messagesAdded": [
                                {
                                    "message": {
                                        "id": "promo-new",
                                        "labelIds": ["INBOX", "CATEGORY_PROMOTIONS"],
                                    }
                                },
                                {
                                    "message": {
                                        "id": "prim-3",
                                        "labelIds": ["INBOX", "UNREAD"],
                                    }
                                },
                            ],
                            "messagesDeleted": [{"message": {"id": "prim-2"}}],
                            "labelsRemoved": [
                                {"message": {"id": "prim-1"}, "labelIds": ["INBOX"]}
                            ],
                        }
                    ],
                },
            )
        if path == "/gmail/v1/users/me/messages/prim-1":
            return httpx.Response(
                200,
                json={
                    "id": "prim-1",
                    "threadId": "tp1",
                    "labelIds": ["INBOX", "UNREAD"],
                    "snippet": "Primary discussion thread.",
                    "payload": {
                        "headers": [
                            {"name": "Subject", "value": "Primary Thread 1"},
                            {"name": "From", "value": "boss@example.com"},
                        ],
                        "body": {"data": _b64url("Please review primary milestone.")},
                    },
                },
            )
        if path == "/gmail/v1/users/me/messages/prim-2":
            return httpx.Response(
                200,
                json={
                    "id": "prim-2",
                    "threadId": "tp2",
                    "labelIds": ["INBOX"],
                    "snippet": "Primary note 2.",
                    "payload": {
                        "headers": [
                            {"name": "Subject", "value": "Primary Thread 2"},
                            {"name": "From", "value": "peer@example.com"},
                        ],
                        "body": {"data": _b64url("Follow-up note.")},
                    },
                },
            )
        if path == "/gmail/v1/users/me/messages/prim-3":
            return httpx.Response(
                200,
                json={
                    "id": "prim-3",
                    "threadId": "tp3",
                    "labelIds": ["INBOX", "UNREAD"],
                    "snippet": "Fresh primary email.",
                    "payload": {
                        "headers": [
                            {"name": "Subject", "value": "Fresh Primary Mail"},
                            {"name": "From", "value": "cto@example.com"},
                        ],
                        "body": {"data": _b64url("Fresh message content.")},
                    },
                },
            )
        if path == "/gmail/v1/users/me/messages/promo-stray":
            return httpx.Response(
                200,
                json={
                    "id": "promo-stray",
                    "threadId": "tps",
                    "labelIds": ["INBOX", "CATEGORY_PROMOTIONS"],
                    "snippet": "50% off sale!",
                    "payload": {
                        "headers": [
                            {"name": "Subject", "value": "Mega Sale Promo"},
                            {"name": "From", "value": "deals@shop.example"},
                        ],
                        "body": {"data": _b64url("Buy now!")},
                    },
                },
            )
        return httpx.Response(404)

    client, app, _ = _setup_google_app(tmp_path, httpx.MockTransport(handler))
    try:
        _seed_connected_google(app)

        # Legacy pre-fix DB state: old historyId without filter version + promo/update rows.
        app.state.google_oauth_service.update_sync_metadata(gmail_history_id="150")
        with app.state.db_manager.session_scope() as session:
            promo_src = SourceRecord(
                source_type="gmail",
                external_id="legacy-promo",
                title="Old Promotion Offer",
                observed_at=datetime.now(UTC),
                metadata_json={
                    "sender": "promo@shop.example",
                    "labels": ["INBOX", "CATEGORY_PROMOTIONS"],
                },
            )
            upd_src = SourceRecord(
                source_type="gmail",
                external_id="legacy-update",
                title="Old Automated Update",
                observed_at=datetime.now(UTC),
                metadata_json={
                    "sender": "noreply@updates.example",
                    "labels": ["INBOX", "CATEGORY_UPDATES"],
                },
            )
            session.add_all([promo_src, upd_src])
            session.flush()
            session.add_all(
                [
                    ExternalObjectMap(
                        provider="google",
                        object_type="gmail_message",
                        external_id="legacy-promo",
                        repository_full_name="gmail:inbox",
                        source_record_id=promo_src.id,
                        content_hash="old1",
                    ),
                    ExternalObjectMap(
                        provider="google",
                        object_type="gmail_message",
                        external_id="legacy-update",
                        repository_full_name="gmail:inbox",
                        source_record_id=upd_src.id,
                        content_hash="old2",
                    ),
                    ProposedTask(
                        source_record_id=promo_src.id,
                        message_external_id="legacy-promo",
                        subject="Old Promotion Offer",
                        proposed_title="Redeem old promo coupon",
                        suggested_priority="low",
                        confidence=0.6,
                        extraction_method="rule_extracted",
                        evidence_excerpt="Limited time offer",
                        status="pending",
                    ),
                ]
            )

        # 1. Sync upgrades filter -> queries Primary Inbox and prunes legacy promo/update/stray!
        r1 = client.post(
            "/api/v1/integrations/google/sync",
            json={"sync_gmail": True, "sync_calendar": False},
        )
        assert r1.status_code == 200
        run1 = r1.json()["runs"][0]
        assert run1["sync_mode"] == "initial"
        assert run1["items_removed"] == 2
        assert run1["items_upserted"] == 2
        assert any(
            "in:inbox -category:promotions -category:updates -category:social -category:forums"
            in q
            for q in queries_seen
        )
        assert any("is:unread" in q for q in queries_seen)
        assert not any("after:" in q for q in queries_seen)

        msgs1 = client.get("/api/v1/integrations/google/messages").json()
        ext_ids_1 = {m["external_id"] for m in msgs1["items"]}
        assert ext_ids_1 == {"prim-1", "prim-2"}
        # Unconfirmed ProposedTask from removed promotion mail was cleaned up too.
        pending1 = client.get("/api/v1/integrations/google/proposed-tasks").json()
        assert all(p["message_external_id"] != "legacy-promo" for p in pending1["items"])

        # Confirm proposal on prim-1 before archiving/deleting prim-1 & prim-2 in Gmail.
        prim1_prop = next(
            p for p in pending1["items"] if p["message_external_id"] == "prim-1"
        )
        assert (
            client.post(
                f"/api/v1/integrations/google/proposed-tasks/{prim1_prop['id']}/confirm",
                json={},
            ).status_code
            == 200
        )

        # 2. Incremental sync: promo-new ignored, prim-2 deleted, prim-1 archived -> prim-3 only!
        r2 = client.post(
            "/api/v1/integrations/google/sync",
            json={"sync_gmail": True, "sync_calendar": False},
        )
        assert r2.status_code == 200
        run2 = r2.json()["runs"][0]
        assert run2["sync_mode"] == "incremental"
        assert run2["items_removed"] == 2

        msgs2 = client.get("/api/v1/integrations/google/messages").json()
        assert [m["external_id"] for m in msgs2["items"]] == ["prim-3"]

        # Provenance on confirmed Task from prim-1 remains intact cleanly (`unavailable`).
        with app.state.db_manager.session_scope() as session:
            kept_src = session.scalar(
                select(SourceRecord).where(SourceRecord.external_id == "prim-1")
            )
            deleted_unlinked = session.scalar(
                select(SourceRecord).where(SourceRecord.external_id == "prim-2")
            )
            assert kept_src is not None and kept_src.freshness_status == "unavailable"
            assert deleted_unlinked is None
    finally:
        app.state.db_manager.dispose()


def test_calendar_sync_timezones_all_day_recurring_conflicts_and_tools(tmp_path: Path) -> None:
    """Test timezone normalization, all-day, RRULE, overlap detection, 410 recovery, & tools."""
    now = datetime.now(UTC).replace(hour=10, minute=0, second=0, microsecond=0)
    ev1_start = (now + timedelta(days=1)).isoformat()
    ev1_end = (now + timedelta(days=1, hours=1)).isoformat()
    # Overlapping timed event in -05:00 offset equal to 10:30..11:30 UTC:
    ny_start = (now + timedelta(days=1, minutes=30) - timedelta(hours=5)).strftime(
        "%Y-%m-%dT%H:%M:%S-05:00"
    )
    ny_end = (now + timedelta(days=1, hours=1, minutes=30) - timedelta(hours=5)).strftime(
        "%Y-%m-%dT%H:%M:%S-05:00"
    )
    all_day_date = (now + timedelta(days=2)).date().isoformat()
    all_day_end = (now + timedelta(days=3)).date().isoformat()

    mode = {"step": "initial"}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/calendar/v3/calendars/primary/events":
            qs = parse_qs(request.url.query.decode("utf-8"))
            if "syncToken" in qs and mode["step"] == "expired":
                return httpx.Response(
                    410,
                    json={"error": {"message": "Sync token is no longer valid"}},
                )
            return httpx.Response(
                200,
                json={
                    "timeZone": "UTC",
                    "nextSyncToken": "sync_tok_v2",
                    "items": [
                        {
                            "id": "cal-1",
                            "summary": "Standup Sync",
                            "status": "confirmed",
                            "recurrence": ["RRULE:FREQ=WEEKLY;BYDAY=MO,WE"],
                            "start": {"dateTime": ev1_start, "timeZone": "UTC"},
                            "end": {"dateTime": ev1_end, "timeZone": "UTC"},
                            "attendees": [{"email": "dev@example.com"}],
                        },
                        {
                            "id": "cal-2",
                            "summary": "Client Review",
                            "status": "confirmed",
                            "location": "Room A",
                            "start": {"dateTime": ny_start, "timeZone": "America/New_York"},
                            "end": {"dateTime": ny_end, "timeZone": "America/New_York"},
                        },
                        {
                            "id": "cal-all-day",
                            "summary": "Release Freeze",
                            "status": "confirmed",
                            "start": {"date": all_day_date},
                            "end": {"date": all_day_end},
                        },
                    ],
                },
            )
        return httpx.Response(404)

    client, app, _ = _setup_google_app(tmp_path, httpx.MockTransport(handler))
    try:
        _seed_connected_google(app)
        proj = client.post("/api/v1/projects", json={"name": "Atlas"}).json()

        sync_res = client.post(
            "/api/v1/integrations/google/sync",
            json={"sync_gmail": False, "sync_calendar": True},
        )
        assert sync_res.status_code == 200
        assert sync_res.json()["runs"][0]["items_upserted"] == 3

        events_res = client.get("/api/v1/integrations/google/calendar/events")
        assert events_res.status_code == 200
        ev_body = events_res.json()
        assert ev_body["total"] == 3
        assert ev_body["conflict_count"] == 2
        by_ext = {e["external_id"]: e for e in ev_body["items"]}
        assert by_ext["cal-1"]["recurrence_rule"] == "RRULE:FREQ=WEEKLY;BYDAY=MO,WE"
        assert by_ext["cal-2"]["timezone"] == "America/New_York"
        assert by_ext["cal-2"]["has_conflict"] is True
        assert by_ext["cal-all-day"]["is_all_day"] is True
        assert by_ext["cal-all-day"]["has_conflict"] is False

        # Explicit calendar event -> project link.
        link_ev = client.put(
            f"/api/v1/integrations/google/calendar/events/{by_ext['cal-1']['id']}/project",
            json={"project_id": proj["id"]},
        )
        assert link_ev.status_code == 200
        assert link_ev.json()["linked_project_id"] == proj["id"]

        # Simulate 410 syncToken expiry -> recovers cleanly.
        mode["step"] = "expired"
        res_410 = client.post(
            "/api/v1/integrations/google/sync",
            json={"sync_gmail": False, "sync_calendar": True},
        )
        assert res_410.status_code == 200
        assert res_410.json()["runs"][0]["sync_mode"] == "initial_fallback"
        assert any("410" in w for w in res_410.json()["warnings"])

        # Seed a Gmail record & test all 4 harness read-only tools + agent role isolation.
        with app.state.db_manager.session_scope() as session:
            src = SourceRecord(
                source_type="gmail",
                external_id="gmsg-tool-1",
                title="Sprint Update",
                uri="https://mail.google.com/mail/u/0/#all/gmsg-tool-1",
                observed_at=datetime.now(UTC),
                metadata_json={
                    "sender": "pm@example.com",
                    "snippet": "Sprint milestone is ready.",
                    "body_excerpt": "Sprint milestone is ready for review.",
                    "untrusted_origin": True,
                },
            )
            session.add(src)
            session.flush()
            session.add(
                ExternalObjectMap(
                    provider="google",
                    object_type="gmail_message",
                    external_id="gmsg-tool-1",
                    repository_full_name="gmail:inbox",
                    source_record_id=src.id,
                    content_hash="abc",
                )
            )
            tool_src_id = str(src.id)

        import asyncio

        ctx = ToolExecutionContext(
            request_id="req_tool_test_1",
            run_id="run_tool_test_1",
            graph_thread_id="thr_tool_test_1",
            actor="assistant",
            origin_untrusted=True,
        )
        ex = app.state.tool_execution_service

        r_search = asyncio.run(
            ex.execute(tool_name="search_email_metadata", raw_args={"query": "Sprint"}, context=ctx)
        )
        assert r_search.status == "success"
        assert len(r_search.data["messages"]) == 1

        r_detail = asyncio.run(
            ex.execute(
                tool_name="get_email_message_detail",
                raw_args={"source_record_id": tool_src_id},
                context=ctx,
            )
        )
        assert r_detail.status == "success"
        assert r_detail.data["found"] is True

        r_cal = asyncio.run(
            ex.execute(tool_name="list_calendar_events", raw_args={"window_days": 7}, context=ctx)
        )
        assert r_cal.status == "success"
        assert len(r_cal.data["events"]) == 3

        r_win = asyncio.run(
            ex.execute(
                tool_name="find_schedule_windows",
                raw_args={"days_ahead": 3, "min_minutes": 60},
                context=ctx,
            )
        )
        assert r_win.status == "success"
        assert len(r_win.data["free_windows"]) > 0

        # Agent role isolation check: ResearchAgent must NOT have Gmail/Calendar tools;
        # CommunicationAgent must NOT have Calendar tools; PlanningAgent must NOT have Gmail tools.
        from app.agents import build_default_agent_registry

        agents = build_default_agent_registry()
        assert "search_email_metadata" not in agents.get("research_agent").allowed_tool_names
        assert "list_calendar_events" not in agents.get("communication_agent").allowed_tool_names
        assert "search_email_metadata" not in agents.get("planning_agent").allowed_tool_names
        assert "search_email_metadata" in agents.get("communication_agent").allowed_tool_names
        assert "find_schedule_windows" in agents.get("planning_agent").allowed_tool_names
    finally:
        app.state.db_manager.dispose()
