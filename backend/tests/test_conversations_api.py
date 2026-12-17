"""Phase 04 tests: Alembic migrations, repositories, restart persistence, and offline DB."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from pathlib import Path

import httpx
import pytest
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import inspect, select

from alembic import command
from app.core.config import Settings
from app.database.engine import (
    DatabaseConfigurationError,
    DatabaseManager,
    validate_local_database_url,
)
from app.database.models.conversations import Message
from app.integrations.ollama.client import OllamaClient, OllamaCompletion, OllamaStreamChunk
from app.main import create_app
from app.schemas.chat import ChatRequest, ModelHealthStatus
from app.services.model_service import ModelService, OllamaModelProvider, StreamOutcome

BACKEND_DIR = Path(__file__).resolve().parents[1]


def _run_alembic_upgrade(db_url: str) -> None:
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    command.upgrade(cfg, "head")


def _run_alembic_downgrade(db_url: str) -> None:
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    command.downgrade(cfg, "base")


def _settings_for_db(db_url: str | None) -> Settings:
    return Settings(
        app_env="test",
        database_url=db_url,
        ollama_base_url="http://127.0.0.1:11434",
        ollama_model="qwen3:4b-instruct",
        ollama_timeout_seconds=30.0,
    )


def _mock_model_service(cfg: Settings, reply_text: str = "Persisted answer.") -> ModelService:
    captured_requests: list[dict[str, object]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": "qwen3:4b-instruct"}]})
        if request.url.path == "/api/chat":
            body = json.loads(request.content.decode("utf-8"))
            captured_requests.append(body)
            if body.get("stream"):
                lines = "\n".join(
                    [
                        json.dumps(
                            {
                                "message": {"role": "assistant", "content": reply_text},
                                "done": False,
                            }
                        ),
                        json.dumps(
                            {
                                "message": {"role": "assistant", "content": ""},
                                "done": True,
                                "done_reason": "stop",
                                "eval_count": 3,
                            }
                        ),
                    ]
                )
                return httpx.Response(200, content=lines.encode("utf-8"))
            return httpx.Response(
                200,
                json={
                    "message": {"role": "assistant", "content": reply_text},
                    "done_reason": "stop",
                    "prompt_eval_count": 10,
                    "eval_count": 3,
                },
            )
        return httpx.Response(404)

    client = OllamaClient(
        base_url=cfg.ollama_base_url,
        model=cfg.ollama_model,
        transport=httpx.MockTransport(handler),
    )
    svc = ModelService(settings=cfg, provider=OllamaModelProvider(client, cfg.ollama_model))
    svc._captured_requests = captured_requests  # type: ignore[attr-defined]
    return svc


def test_loopback_database_url_validation() -> None:
    """Rejects remote database hosts while allowing loopback PostgreSQL."""
    assert (
        validate_local_database_url("postgresql+psycopg://atlas:pw@127.0.0.1:5432/atlas")
        == "postgresql+psycopg://atlas:pw@127.0.0.1:5432/atlas"
    )
    with pytest.raises(DatabaseConfigurationError):
        validate_local_database_url("postgresql+psycopg://atlas:pw@db.example.com:5432/atlas")


def test_alembic_migration_upgrade_and_downgrade_from_zero(tmp_path: Path) -> None:
    """Alembic builds conversations and messages schema cleanly from empty DB and downgrades."""
    db_file = tmp_path / "migration_test.db"
    db_url = f"sqlite+pysqlite:///{db_file.as_posix()}"

    _run_alembic_upgrade(db_url)

    manager = DatabaseManager(database_url=db_url, allow_sqlite=True)
    try:
        health = manager.check_health()
        assert health.status == "reachable"
        assert health.schema_ready is True

        assert manager.engine is not None
        insp = inspect(manager.engine)
        assert insp.has_table("conversations")
        assert insp.has_table("messages")
        msg_cols = {col["name"] for col in insp.get_columns("messages")}
        expected_cols = {
            "id",
            "conversation_id",
            "role",
            "content",
            "status",
            "created_at",
            "metadata",
        }
        assert expected_cols <= msg_cols
    finally:
        manager.dispose()

    _run_alembic_downgrade(db_url)
    manager_after = DatabaseManager(database_url=db_url, allow_sqlite=True)
    try:
        assert manager_after.check_health().schema_ready is False
    finally:
        manager_after.dispose()


def test_conversation_list_pagination_and_message_ordering(tmp_path: Path) -> None:
    """Covers create, list pagination, retrieve, and chronological message ordering."""
    db_url = f"sqlite+pysqlite:///{(tmp_path / 'conv_service.db').as_posix()}"
    _run_alembic_upgrade(db_url)

    cfg = _settings_for_db(db_url)
    client = TestClient(create_app(cfg, model_service=_mock_model_service(cfg)))

    created_ids: list[str] = []
    for title in ("First topic", "Second topic", "Third topic"):
        res = client.post("/api/v1/conversations", json={"title": title})
        assert res.status_code == 201
        created_ids.append(res.json()["id"])

    page1 = client.get("/api/v1/conversations?limit=2&offset=0").json()
    assert page1["total"] == 3
    assert len(page1["items"]) == 2
    assert page1["has_more"] is True
    assert [item["title"] for item in page1["items"]] == ["Third topic", "Second topic"]

    page2 = client.get("/api/v1/conversations?limit=2&offset=2").json()
    assert len(page2["items"]) == 1
    assert page2["has_more"] is False
    assert page2["items"][0]["id"] == created_ids[0]

    missing = client.get("/api/v1/conversations/00000000-0000-0000-0000-000000000000")
    assert missing.status_code == 404
    assert missing.json()["code"] == "conversation_not_found"

    invalid = client.get("/api/v1/conversations/not-a-uuid")
    assert invalid.status_code == 422
    assert invalid.json()["code"] == "invalid_conversation_id"


def test_chat_persists_turns_and_survives_app_restart(tmp_path: Path) -> None:
    """Chat saves user & assistant messages and history survives a fresh app restart."""
    db_url = f"sqlite+pysqlite:///{(tmp_path / 'restart_test.db').as_posix()}"
    _run_alembic_upgrade(db_url)

    cfg = _settings_for_db(db_url)
    svc1 = _mock_model_service(cfg, reply_text="First saved reply.")
    app1 = create_app(cfg, model_service=svc1)
    client1 = TestClient(app1)

    chat1 = client1.post(
        "/api/v1/chat",
        json={"content": "Remember ATLAS milestone one.", "stream": True},
    )
    assert chat1.status_code == 200
    assert "First saved reply." in chat1.text

    convs = client1.get("/api/v1/conversations").json()
    assert convs["total"] == 1
    conv_id = convs["items"][0]["id"]
    assert convs["items"][0]["message_count"] == 2

    # Simulate backend restart: dispose old DB manager and construct brand-new FastAPI app
    app1.state.db_manager.dispose()

    svc2 = _mock_model_service(cfg, reply_text="Follow-up reply.")
    app2 = create_app(cfg, model_service=svc2)
    client2 = TestClient(app2)

    detail_before = client2.get(f"/api/v1/conversations/{conv_id}").json()
    assert len(detail_before["messages"]) == 2
    assert detail_before["messages"][0]["role"] == "user"
    assert detail_before["messages"][0]["content"] == "Remember ATLAS milestone one."
    assert detail_before["messages"][1]["role"] == "assistant"
    assert detail_before["messages"][1]["status"] == "completed"

    # Follow-up turn loads saved history from DB on restarted backend
    chat2 = client2.post(
        "/api/v1/chat",
        json={"conversation_id": conv_id, "content": "What did I tell you?", "stream": False},
    )
    assert chat2.status_code == 200
    sent_payload = svc2._captured_requests[-1]  # type: ignore[attr-defined]
    roles_sent = [m["role"] for m in sent_payload["messages"]]  # type: ignore[index]
    assert roles_sent == ["system", "user", "assistant", "user"]

    detail_after = client2.get(f"/api/v1/conversations/{conv_id}").json()
    assert detail_after["total_messages"] == 4
    assert [m["content"] for m in detail_after["messages"]] == [
        "Remember ATLAS milestone one.",
        "First saved reply.",
        "What did I tell you?",
        "Follow-up reply.",
    ]
    app2.state.db_manager.dispose()


def test_incomplete_stream_never_marked_completed(tmp_path: Path) -> None:
    """Client disconnect mid-stream persists partial output as incomplete, not completed."""
    db_url = f"sqlite+pysqlite:///{(tmp_path / 'incomplete.db').as_posix()}"
    _run_alembic_upgrade(db_url)

    class InterruptibleProvider:
        model_name = "qwen3:4b-instruct"

        async def check_health(self) -> ModelHealthStatus:
            return ModelHealthStatus(
                status="reachable",
                provider="ollama",
                model=self.model_name,
                model_installed=True,
                detail="ok",
            )

        async def chat_complete(self, **kwargs: object) -> OllamaCompletion:
            return OllamaCompletion(text="done")

        async def chat_stream(self, **kwargs: object) -> AsyncIterator[OllamaStreamChunk]:
            yield OllamaStreamChunk(delta_text="Partial draft ", done=False)
            await asyncio.sleep(1.0)
            yield OllamaStreamChunk(delta_text="never reached", done=True)

    cfg = _settings_for_db(db_url)
    model_svc = ModelService(settings=cfg, provider=InterruptibleProvider())
    app = create_app(cfg, model_service=model_svc)
    conv_svc = app.state.conversation_service

    conv_id, _ = conv_svc.prepare_chat_turn(conversation_id=None, user_content="Write a draft")
    c_id, msgs, max_tok, slot = model_svc.prepare_stream(
        request_id="req-inc",
        payload=ChatRequest(conversation_id=conv_id, content="Write a draft"),
    )
    outcome = StreamOutcome(chunks=[])

    async def simulate_disconnect() -> None:
        stream = model_svc.stream_events(
            request_id="req-inc",
            conversation_id=c_id,
            messages=msgs,
            max_tokens=max_tok,
            temperature=0.2,
            slot=slot,
            outcome=outcome,
        )
        await anext(stream)  # message_start
        await anext(stream)  # first partial token
        await stream.aclose()  # client aborted before message_end

    asyncio.run(simulate_disconnect())
    assert outcome.completed is False
    assert outcome.text == "Partial draft "

    conv_svc.record_assistant_turn(
        conversation_id=conv_id,
        content=outcome.text,
        status="incomplete",
        metadata={"partial": True},
    )

    detail = conv_svc.get_conversation_detail(conversation_id=conv_id)
    assert len(detail.messages) == 2
    assert detail.messages[1].status == "incomplete"
    assert detail.messages[1].content == "Partial draft "
    app.state.db_manager.dispose()


def test_database_offline_returns_clean_readiness_and_503_without_secrets() -> None:
    """Offline PostgreSQL never crashes startup and never leaks DB credentials."""
    secret_url = "postgresql+psycopg://atlas_dev:SuperSecretDBPass99@127.0.0.1:59999/atlas"
    cfg = _settings_for_db(secret_url)
    app = create_app(cfg, model_service=_mock_model_service(cfg))
    client = TestClient(app)

    ready = client.get("/health/ready")
    assert ready.status_code == 200
    ready_data = ready.json()
    assert ready_data["status"] == "degraded"
    assert ready_data["dependencies"]["database"]["status"] == "unavailable"
    assert "SuperSecretDBPass99" not in ready.text

    sys_status = client.get("/api/v1/system/status")
    assert sys_status.status_code == 200
    assert sys_status.json()["services"]["database"]["status"] == "unavailable"
    assert sys_status.json()["capabilities"]["conversations"]["available"] is False

    convs = client.get("/api/v1/conversations")
    assert convs.status_code == 503
    assert convs.json()["code"] == "database_unavailable"
    assert "SuperSecretDBPass99" not in convs.text

    chat_res = client.post("/api/v1/chat", json={"content": "Hello", "stream": False})
    assert chat_res.status_code == 503
    assert chat_res.json()["code"] == "database_unavailable"
    app.state.db_manager.dispose()


def test_delete_conversation_cascades_messages_and_handles_missing(tmp_path: Path) -> None:
    """Deleting a conversation removes it and its messages from the DB across restarts."""
    db_url = f"sqlite+pysqlite:///{(tmp_path / 'delete_conv.db').as_posix()}"
    _run_alembic_upgrade(db_url)

    cfg = _settings_for_db(db_url)
    app1 = create_app(cfg, model_service=_mock_model_service(cfg, reply_text="Hi there!"))
    client1 = TestClient(app1)

    chat_res = client1.post(
        "/api/v1/chat",
        json={"content": "Hi say hello", "stream": False},
    )
    assert chat_res.status_code == 200

    convs = client1.get("/api/v1/conversations").json()
    assert convs["total"] == 1
    conv_id = convs["items"][0]["id"]

    delete_res = client1.delete(f"/api/v1/conversations/{conv_id}")
    assert delete_res.status_code == 200
    assert delete_res.json() == {"deleted": True, "conversation_id": conv_id}

    # Verify both conversation and child messages are gone in DB
    after_list = client1.get("/api/v1/conversations").json()
    assert after_list["total"] == 0
    with app1.state.db_manager.session_scope() as session:
        remaining_msgs = list(session.scalars(select(Message)).all())
        assert remaining_msgs == []

    # Second delete returns 404, invalid UUID returns 422
    assert client1.delete(f"/api/v1/conversations/{conv_id}").status_code == 404
    assert client1.delete("/api/v1/conversations/not-a-uuid").status_code == 422
    app1.state.db_manager.dispose()

    # Restart backend and verify conversation remains deleted
    app2 = create_app(cfg, model_service=_mock_model_service(cfg))
    client2 = TestClient(app2)
    assert client2.get("/api/v1/conversations").json()["total"] == 0
    app2.state.db_manager.dispose()
