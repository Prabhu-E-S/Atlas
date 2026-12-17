"""Provider-neutral local model service with concurrency control and capability metadata."""

from __future__ import annotations

import json
import time
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Protocol
from uuid import uuid4

from app.core.config import Settings
from app.core.errors import AtlasAPIError, ModelBusyError
from app.integrations.ollama.client import OllamaClient, OllamaCompletion, OllamaStreamChunk
from app.schemas.chat import (
    ChatRequest,
    ChatResponse,
    ModelHealthStatus,
    ProviderCapabilityRecord,
)

_BASELINE_SYSTEM_PROMPT = (
    "You are ATLAS, a local-first personal intelligence assistant. "
    "Answer clearly and concisely based only on the user's request and provided context. "
    "Do not claim to have executed external tools, read files, or modified external services; "
    "if you do not know something, state that clearly."
)


def _build_system_prompt(base_prompt: str) -> str:
    now_local = datetime.now().astimezone()
    now_utc = now_local.astimezone(UTC)
    local_str = now_local.strftime("%A, %B %d, %Y, %I:%M:%S %p %Z (%z)")
    utc_str = now_utc.strftime("%Y-%m-%d %H:%M:%S UTC")
    return (
        f"{base_prompt}\n"
        f"Current local date and time: {local_str} (UTC: {utc_str}). "
        "Always use this exact timestamp when asked for the current date or time."
    )

# Empirically benchmarked capability records for tested local models (Phase 03).
_BENCHMARKED_CAPABILITIES: dict[str, dict[str, object]] = {
    "qwen3:4b-instruct": {
        "supports_structured_output": True,
        "supports_tool_calling": True,
        "verified": True,
        "notes": (
            "Benchmarked locally (Q4_K_M, ~2.5 GB disk, ~3.2 GB RAM on CPU): "
            "supports streaming, JSON schema output, and tool_calls formatting. "
            "Tool execution remains disabled until Phase 07/08 harness validation."
        ),
    }
}


class ModelProvider(Protocol):
    """Abstract provider interface keeping ATLAS decoupled from a specific runtime."""

    @property
    def model_name(self) -> str: ...

    async def check_health(self) -> ModelHealthStatus: ...

    async def chat_complete(
        self,
        *,
        messages: list[dict[str, str]],
        max_tokens: int,
        temperature: float,
    ) -> OllamaCompletion: ...

    def chat_stream(
        self,
        *,
        messages: list[dict[str, str]],
        max_tokens: int,
        temperature: float,
    ) -> AsyncIterator[OllamaStreamChunk]: ...


class OllamaModelProvider:
    """ModelProvider implementation backed by the local OllamaClient."""

    def __init__(self, client: OllamaClient, model: str) -> None:
        self._client = client
        self._model = model

    @property
    def model_name(self) -> str:
        return self._model

    async def check_health(self) -> ModelHealthStatus:
        return await self._client.check_health()

    async def chat_complete(
        self,
        *,
        messages: list[dict[str, str]],
        max_tokens: int,
        temperature: float,
    ) -> OllamaCompletion:
        return await self._client.chat_complete(
            messages=messages,
            max_tokens=max_tokens,
            temperature=temperature,
        )

    def chat_stream(
        self,
        *,
        messages: list[dict[str, str]],
        max_tokens: int,
        temperature: float,
    ) -> AsyncIterator[OllamaStreamChunk]:
        return self._client.chat_stream(
            messages=messages,
            max_tokens=max_tokens,
            temperature=temperature,
        )


@dataclass
class GenerationSlot:
    """Idempotent handle tracking one active inference concurrency slot."""

    _release_cb: callable  # type: ignore[valid-type]
    _released: bool = False

    def release(self) -> None:
        if not self._released:
            self._released = True
            self._release_cb()


@dataclass
class StreamOutcome:
    """Mutable collector tracking partial/completed stream output for persistence."""

    chunks: list[str]
    completed: bool = False
    errored: bool = False
    error_code: str | None = None
    finish_reason: str = "stop"
    completion_tokens: int | None = None
    duration_ms: int | None = None

    @property
    def text(self) -> str:
        return "".join(self.chunks)


def format_sse_event(event_name: str, data: dict[str, object]) -> str:
    """Format a documented server-sent event frame."""
    return f"event: {event_name}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


class ModelService:
    """Provider-neutral model service enforcing input limits, timeouts, and concurrency."""

    def __init__(
        self,
        *,
        settings: Settings,
        provider: ModelProvider | None = None,
    ) -> None:
        self._settings = settings
        self._provider: ModelProvider = provider or OllamaModelProvider(
            OllamaClient(
                base_url=settings.ollama_base_url,
                model=settings.ollama_model,
                timeout_seconds=settings.ollama_timeout_seconds,
                connect_timeout_seconds=settings.ollama_connect_timeout_seconds,
            ),
            model=settings.ollama_model,
        )
        self._active_generations = 0

    @classmethod
    def from_settings(cls, settings: Settings) -> ModelService:
        """Construct default ModelService using configured local Ollama provider."""
        return cls(settings=settings)

    @property
    def model_name(self) -> str:
        """Return configured model identifier for the active provider."""
        return self._provider.model_name

    def _acquire_slot(self) -> GenerationSlot:
        if self._active_generations >= self._settings.model_max_concurrent_requests:
            raise ModelBusyError()
        self._active_generations += 1

        def _release() -> None:
            self._active_generations = max(0, self._active_generations - 1)

        return GenerationSlot(_release_cb=_release)

    def validate_input(self, payload: ChatRequest) -> None:
        """Validate request input bounds before acquiring resources."""
        if len(payload.content) > self._settings.model_max_input_chars:
            raise AtlasAPIError(
                code="input_too_long",
                message=(
                    f"Message exceeds maximum allowed length of "
                    f"{self._settings.model_max_input_chars} characters."
                ),
                status_code=422,
            )

    def ensure_slot_available(self) -> None:
        """Check whether the single inference concurrency slot is currently free."""
        if self._active_generations >= self._settings.model_max_concurrent_requests:
            raise ModelBusyError()

    def _validate_and_build_messages(
        self,
        payload: ChatRequest,
        *,
        system_prompt_override: str | None = None,
    ) -> tuple[str, list[dict[str, str]], int]:
        self.validate_input(payload)

        conversation_id = payload.conversation_id or str(uuid4())
        bounded_max_tokens = min(
            payload.options.max_tokens,
            self._settings.model_max_output_tokens,
        )

        messages: list[dict[str, str]] = [
            {
                "role": "system",
                "content": _build_system_prompt(
                    system_prompt_override or _BASELINE_SYSTEM_PROMPT
                ),
            },
        ]
        for turn in payload.history:
            messages.append({"role": turn.role, "content": turn.content})
        messages.append({"role": "user", "content": payload.content})

        return conversation_id, messages, bounded_max_tokens

    async def health(self) -> ModelHealthStatus:
        """Return live reachability and installed-model status."""
        return await self._provider.check_health()

    async def get_capability_record(self) -> ProviderCapabilityRecord:
        """Return provider capability record for the active configured local model."""
        health = await self.health()
        model = self._provider.model_name
        known = _BENCHMARKED_CAPABILITIES.get(model)

        endpoint_mode = "local_loopback" if self._settings.ollama_base_url else "unconfigured"

        if known:
            supports_structured = bool(known["supports_structured_output"])
            supports_tools = bool(known["supports_tool_calling"])
            verified = bool(known["verified"])
            notes = str(known["notes"])
        else:
            supports_structured = False
            supports_tools = False
            verified = False
            notes = (
                f"Model '{model}' has not been benchmarked in ATLAS yet; "
                "structured output and tool calling are marked unverified until tested."
            )

        return ProviderCapabilityRecord(
            provider="ollama",
            model=model,
            endpoint_mode=endpoint_mode,
            supports_streaming=True,
            supports_structured_output=supports_structured,
            supports_tool_calling=supports_tools,
            tool_execution_enabled=False,
            max_concurrent_requests=self._settings.model_max_concurrent_requests,
            timeout_seconds=self._settings.ollama_timeout_seconds,
            verified=verified,
            notes=notes,
            health=health,
        )

    async def generate(
        self,
        *,
        request_id: str,
        payload: ChatRequest,
        system_prompt_override: str | None = None,
    ) -> ChatResponse:
        """Run non-streaming chat completion with single-slot concurrency control."""
        conversation_id, messages, max_tokens = self._validate_and_build_messages(
            payload,
            system_prompt_override=system_prompt_override,
        )
        slot = self._acquire_slot()
        started_at = time.perf_counter()

        try:
            completion = await self._provider.chat_complete(
                messages=messages,
                max_tokens=max_tokens,
                temperature=payload.options.temperature,
            )
            duration_ms = max(1, round((time.perf_counter() - started_at) * 1000))
            finish_reason = "length" if completion.done_reason == "length" else "stop"
            return ChatResponse(
                request_id=request_id,
                conversation_id=conversation_id,
                model=self._provider.model_name,
                content=completion.text,
                finish_reason=finish_reason,
                prompt_tokens=completion.prompt_tokens,
                completion_tokens=completion.completion_tokens,
                duration_ms=duration_ms,
            )
        finally:
            slot.release()

    def prepare_stream(
        self,
        *,
        request_id: str,
        payload: ChatRequest,
        system_prompt_override: str | None = None,
    ) -> tuple[str, list[dict[str, str]], int, GenerationSlot]:
        """Validate request and acquire the single generation slot before opening SSE."""
        conversation_id, messages, max_tokens = self._validate_and_build_messages(
            payload,
            system_prompt_override=system_prompt_override,
        )
        slot = self._acquire_slot()
        return conversation_id, messages, max_tokens, slot

    async def stream_events(
        self,
        *,
        request_id: str,
        conversation_id: str,
        messages: list[dict[str, str]],
        max_tokens: int,
        temperature: float,
        slot: GenerationSlot,
        is_disconnected: callable | None = None,  # type: ignore[valid-type]
        outcome: StreamOutcome | None = None,
        extra_end_fields: dict[str, object] | None = None,
    ) -> AsyncIterator[str]:
        """Yield formatted SSE events and guarantee concurrency slot release."""
        started_at = time.perf_counter()
        finish_reason = "stop"
        completion_tokens: int | None = None
        provider_stream = None

        try:
            yield format_sse_event(
                "message_start",
                {
                    "request_id": request_id,
                    "conversation_id": conversation_id,
                    "model": self._provider.model_name,
                },
            )

            provider_stream = self._provider.chat_stream(
                messages=messages,
                max_tokens=max_tokens,
                temperature=temperature,
            )

            async for chunk in provider_stream:
                if is_disconnected is not None and await is_disconnected():
                    return

                if chunk.delta_text:
                    if outcome is not None:
                        outcome.chunks.append(chunk.delta_text)
                    yield format_sse_event("token", {"text": chunk.delta_text})

                if chunk.done:
                    if chunk.done_reason == "length":
                        finish_reason = "length"
                    if chunk.completion_tokens is not None:
                        completion_tokens = chunk.completion_tokens

            duration_ms = max(1, round((time.perf_counter() - started_at) * 1000))
            if outcome is not None:
                outcome.completed = True
                outcome.finish_reason = finish_reason
                outcome.completion_tokens = completion_tokens
                outcome.duration_ms = duration_ms

            end_payload: dict[str, object] = {
                "request_id": request_id,
                "conversation_id": conversation_id,
                "model": self._provider.model_name,
                "finish_reason": finish_reason,
                "completion_tokens": completion_tokens,
                "duration_ms": duration_ms,
            }
            if extra_end_fields:
                end_payload.update(extra_end_fields)

            yield format_sse_event("message_end", end_payload)
        except AtlasAPIError as exc:
            if outcome is not None:
                outcome.errored = True
                outcome.error_code = exc.code
            yield format_sse_event(
                "error",
                {
                    "code": exc.code,
                    "message": exc.message,
                    "request_id": request_id,
                },
            )
        except Exception:
            if outcome is not None:
                outcome.errored = True
                outcome.error_code = "model_stream_error"
            yield format_sse_event(
                "error",
                {
                    "code": "model_stream_error",
                    "message": "Unexpected error during local model streaming.",
                    "request_id": request_id,
                },
            )
        finally:
            if provider_stream is not None and hasattr(provider_stream, "aclose"):
                try:
                    await provider_stream.aclose()
                except Exception:
                    pass
            slot.release()
