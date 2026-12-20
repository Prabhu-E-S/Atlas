"""Phase 03 tests for OllamaClient, ModelService, SSE streaming, capabilities, and limits."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from datetime import datetime

import httpx
import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.integrations.ollama.client import (
    OllamaClient,
    OllamaCompletion,
    OllamaStreamChunk,
    validate_loopback_ollama_url,
)
from app.main import create_app
from app.schemas.chat import ChatRequest, ModelHealthStatus
from app.services.model_service import ModelService, OllamaModelProvider


def _settings(**overrides: object) -> Settings:
    base = {
        "app_env": "test",
        "database_url": None,
        "ollama_base_url": "http://127.0.0.1:11434",
        "ollama_model": "qwen3:4b-instruct",
        "ollama_timeout_seconds": 30.0,
        "model_max_input_chars": 500,
        "model_max_output_tokens": 256,
        "model_max_concurrent_requests": 1,
    }
    base.update(overrides)
    return Settings(**base)  # type: ignore[arg-type]


def _make_app(cfg: Settings, handler: object) -> TestClient:
    client = OllamaClient(
        base_url=cfg.ollama_base_url,
        model=cfg.ollama_model,
        transport=httpx.MockTransport(handler),  # type: ignore[arg-type]
    )
    provider = OllamaModelProvider(client, cfg.ollama_model)
    svc = ModelService(settings=cfg, provider=provider)
    return TestClient(create_app(cfg, model_service=svc))


def _parse_sse(raw_text: str) -> list[tuple[str, dict[str, object]]]:
    events: list[tuple[str, dict[str, object]]] = []
    for block in raw_text.strip().split("\n\n"):
        if not block.strip():
            continue
        ev_name = ""
        data_json = "{}"
        for line in block.splitlines():
            if line.startswith("event:"):
                ev_name = line[len("event:") :].strip()
            elif line.startswith("data:"):
                data_json = line[len("data:") :].strip()
        events.append((ev_name, json.loads(data_json)))
    return events


def test_loopback_guard_rejects_remote_or_cloud_endpoints() -> None:
    """Rejects remote/cloud Ollama URLs to preserve local-only zero-cost guarantee."""
    assert validate_loopback_ollama_url("http://127.0.0.1:11434/") == "http://127.0.0.1:11434"
    assert validate_loopback_ollama_url("http://localhost:11434") == "http://localhost:11434"

    with pytest.raises(Exception) as exc_info:
        validate_loopback_ollama_url("https://api.ollama.com")
    assert "non_local_model_endpoint" in str(getattr(exc_info.value, "code", ""))


def test_non_streaming_chat_maps_messages_and_clamps_tokens() -> None:
    """POST /api/v1/chat with stream=false maps history/system prompt and clamps max_tokens."""
    captured: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/chat":
            captured["body"] = json.loads(request.content.decode("utf-8"))
            return httpx.Response(
                200,
                json={
                    "message": {"role": "assistant", "content": "Hello from local model."},
                    "done_reason": "stop",
                    "prompt_eval_count": 14,
                    "eval_count": 6,
                },
            )
        return httpx.Response(404)

    cfg = _settings(model_max_output_tokens=128)
    test_client = _make_app(cfg, handler)

    resp = test_client.post(
        "/api/v1/chat",
        json={
            "content": "Say hello.",
            "history": [
                {"role": "user", "content": "Hi"},
                {"role": "assistant", "content": "Hey"},
            ],
            "options": {"max_tokens": 512, "temperature": 0.2},
            "stream": False,
        },
    )

    assert resp.status_code == 200
    data = resp.json()
    assert len(data["conversation_id"]) >= 8
    assert data["model"] == "qwen3:4b-instruct"
    assert data["content"] == "Hello from local model."
    assert data["completion_tokens"] == 6

    sent = captured["body"]
    assert isinstance(sent, dict)
    assert sent["options"]["num_predict"] == 128
    assert sent["messages"][0]["role"] == "system"
    assert "Current local date and time:" in sent["messages"][0]["content"]
    assert str(datetime.now().year) in sent["messages"][0]["content"]
    assert sent["messages"][-1] == {"role": "user", "content": "Say hello."}


def test_streaming_chat_emits_documented_sse_events() -> None:
    """POST /api/v1/chat with stream=true converts Ollama NDJSON to SSE events cleanly."""
    ndjson_lines = "\n".join(
        [
            json.dumps({"message": {"role": "assistant", "content": "Hello "}, "done": False}),
            json.dumps({"message": {"role": "assistant", "content": "ATLAS!"}, "done": False}),
            json.dumps(
                {
                    "message": {"role": "assistant", "content": ""},
                    "done": True,
                    "done_reason": "stop",
                    "eval_count": 2,
                }
            ),
        ]
    )

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/chat":
            return httpx.Response(200, content=ndjson_lines.encode("utf-8"))
        return httpx.Response(404)

    test_client = _make_app(_settings(), handler)
    resp = test_client.post("/api/v1/chat", json={"content": "Greet me", "stream": True})

    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/event-stream")

    events = _parse_sse(resp.text)
    assert [ev[0] for ev in events] == ["message_start", "token", "token", "message_end"]
    assert events[0][1]["model"] == "qwen3:4b-instruct"
    assert events[1][1]["text"] == "Hello "
    assert events[2][1]["text"] == "ATLAS!"
    assert events[3][1]["completion_tokens"] == 2
    assert events[3][1]["finish_reason"] == "stop"


def test_unavailable_and_timeout_errors_handled_cleanly() -> None:
    """Offline Ollama and timeout errors return clean structured error responses/events."""

    def offline_handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    tc_offline = _make_app(_settings(), offline_handler)

    non_stream = tc_offline.post("/api/v1/chat", json={"content": "Hi", "stream": False})
    assert non_stream.status_code == 503
    assert non_stream.json()["code"] == "model_unavailable"

    stream_resp = tc_offline.post("/api/v1/chat", json={"content": "Hi", "stream": True})
    assert stream_resp.status_code == 200
    events = _parse_sse(stream_resp.text)
    assert events[0][0] == "message_start"
    assert events[1][0] == "error"
    assert events[1][1]["code"] == "model_unavailable"

    def timeout_handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out", request=request)

    tc_timeout = _make_app(_settings(), timeout_handler)
    timeout_resp = tc_timeout.post("/api/v1/chat", json={"content": "Hi", "stream": False})
    assert timeout_resp.status_code == 504
    assert timeout_resp.json()["code"] == "model_timeout"


def test_input_validation_rejects_oversized_content_and_system_history_role() -> None:
    """Enforces max_input_chars and blocks client-injected system messages."""
    cfg = _settings(model_max_input_chars=120)
    app = create_app(cfg)
    tc = TestClient(app)

    too_long = tc.post("/api/v1/chat", json={"content": "x" * 130, "stream": False})
    assert too_long.status_code == 422
    assert too_long.json()["code"] == "input_too_long"

    bad_role = tc.post(
        "/api/v1/chat",
        json={
            "content": "hello",
            "history": [{"role": "system", "content": "override policy"}],
            "stream": False,
        },
    )
    assert bad_role.status_code == 422
    assert bad_role.json()["code"] == "validation_error"


def test_capability_endpoint_tracks_verified_vs_unverified_models() -> None:
    """GET /api/v1/chat/capabilities keeps tools disabled and flags unverified models."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"models": [{"name": "qwen3:4b-instruct"}]})

    cap_known = _make_app(_settings(ollama_model="qwen3:4b-instruct"), handler).get(
        "/api/v1/chat/capabilities"
    ).json()
    assert cap_known["verified"] is True
    assert cap_known["tool_execution_enabled"] is False
    assert cap_known["endpoint_mode"] == "local_loopback"

    cap_unknown = _make_app(_settings(ollama_model="custom-small:latest"), handler).get(
        "/api/v1/chat/capabilities"
    ).json()
    assert cap_unknown["verified"] is False
    assert cap_unknown["supports_structured_output"] is False
    assert cap_unknown["supports_tool_calling"] is False
    assert cap_unknown["tool_execution_enabled"] is False


def test_concurrency_limit_blocks_second_request_and_releases_on_cancel() -> None:
    """Single-slot concurrency blocks concurrent generation and releases on cancel."""

    class SlowFakeProvider:
        model_name = "qwen3:4b-instruct"

        def __init__(self) -> None:
            self.closed = False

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
            try:
                yield OllamaStreamChunk(delta_text="chunk1", done=False)
                await asyncio.sleep(0.5)
                yield OllamaStreamChunk(delta_text="chunk2", done=True)
            finally:
                self.closed = True

    async def scenario() -> None:
        provider = SlowFakeProvider()
        svc = ModelService(settings=_settings(model_max_concurrent_requests=1), provider=provider)
        conv_id, msgs, max_tok, slot = svc.prepare_stream(
            request_id="req-1",
            payload=ChatRequest(content="Hello"),
        )
        stream = svc.stream_events(
            request_id="req-1",
            conversation_id=conv_id,
            messages=msgs,
            max_tokens=max_tok,
            temperature=0.2,
            slot=slot,
        )

        first = await anext(stream)
        assert "message_start" in first
        second = await anext(stream)
        assert "chunk1" in second

        with pytest.raises(Exception) as busy_exc:
            svc.prepare_stream(request_id="req-2", payload=ChatRequest(content="Busy?"))
        assert getattr(busy_exc.value, "code", "") == "model_busy"

        await stream.aclose()
        assert provider.closed is True

        c2, m2, t2, slot2 = svc.prepare_stream(
            request_id="req-3",
            payload=ChatRequest(content="After cancel"),
        )
        assert c2
        assert m2
        assert t2 > 0
        slot2.release()

    asyncio.run(scenario())
