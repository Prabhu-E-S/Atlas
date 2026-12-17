"""Local-only Ollama HTTP adapter with NDJSON stream parsing and health checks."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlparse

import httpx

from app.core.errors import ModelTimeoutError, ModelUnavailableError
from app.schemas.chat import ModelHealthStatus

_ALLOWED_LOCAL_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})


@dataclass(slots=True)
class OllamaStreamChunk:
    """Normalized chunk parsed from Ollama /api/chat NDJSON stream."""

    delta_text: str
    done: bool
    done_reason: str | None = None
    prompt_tokens: int | None = None
    completion_tokens: int | None = None


@dataclass(slots=True)
class OllamaCompletion:
    """Normalized non-streaming completion from Ollama /api/chat."""

    text: str
    done_reason: str | None = None
    prompt_tokens: int | None = None
    completion_tokens: int | None = None


def validate_loopback_ollama_url(base_url: str) -> str:
    """Ensure the Ollama endpoint resolves strictly to local loopback."""
    parsed = urlparse(base_url.strip())
    if parsed.scheme not in {"http", "https"}:
        raise ModelUnavailableError(
            "Invalid local Ollama URL scheme.",
            code="invalid_model_endpoint",
        )
    host = (parsed.hostname or "").lower()
    if host not in _ALLOWED_LOCAL_HOSTS:
        raise ModelUnavailableError(
            "Ollama endpoint must bind to localhost or 127.0.0.1.",
            code="non_local_model_endpoint",
        )
    return base_url.rstrip("/")


class OllamaClient:
    """Async HTTP client communicating exclusively with a local Ollama instance."""

    def __init__(
        self,
        *,
        base_url: str | None,
        model: str,
        timeout_seconds: float = 120.0,
        connect_timeout_seconds: float = 5.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._raw_base_url = base_url
        self._model = model
        self._timeout_seconds = timeout_seconds
        self._connect_timeout_seconds = connect_timeout_seconds
        self._transport = transport

    def _resolved_base_url(self) -> str:
        if not self._raw_base_url:
            raise ModelUnavailableError(
                "Local Ollama URL is not configured.",
                code="model_not_configured",
            )
        return validate_loopback_ollama_url(self._raw_base_url)

    def _build_timeout(self) -> httpx.Timeout:
        return httpx.Timeout(
            connect=self._connect_timeout_seconds,
            read=self._timeout_seconds,
            write=10.0,
            pool=5.0,
        )

    def _build_client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            base_url=self._resolved_base_url(),
            timeout=self._build_timeout(),
            transport=self._transport,
        )

    @staticmethod
    def _model_is_installed(configured: str, installed: list[str]) -> bool:
        if configured in installed:
            return True
        if ":" not in configured and f"{configured}:latest" in installed:
            return True
        return False

    async def check_health(self) -> ModelHealthStatus:
        """Check local Ollama reachability and whether the configured model is installed."""
        if not self._raw_base_url:
            return ModelHealthStatus(
                status="not_configured",
                provider="ollama",
                model=self._model,
                model_installed=False,
                detail="Local Ollama endpoint is not configured.",
            )

        try:
            async with self._build_client() as client:
                response = await client.get("/api/tags")
        except ModelUnavailableError as exc:
            return ModelHealthStatus(
                status="unavailable",
                provider="ollama",
                model=self._model,
                model_installed=False,
                detail=exc.message,
            )
        except httpx.TimeoutException:
            return ModelHealthStatus(
                status="unavailable",
                provider="ollama",
                model=self._model,
                model_installed=False,
                detail="Local Ollama health check timed out.",
            )
        except httpx.HTTPError:
            return ModelHealthStatus(
                status="unavailable",
                provider="ollama",
                model=self._model,
                model_installed=False,
                detail="Local Ollama service is offline or unreachable.",
            )

        if response.status_code != 200:
            return ModelHealthStatus(
                status="unavailable",
                provider="ollama",
                model=self._model,
                model_installed=False,
                detail=f"Local Ollama returned status {response.status_code}.",
            )

        try:
            payload = response.json()
        except ValueError:
            return ModelHealthStatus(
                status="unavailable",
                provider="ollama",
                model=self._model,
                model_installed=False,
                detail="Local Ollama returned an invalid tag list response.",
            )

        raw_models = payload.get("models") if isinstance(payload, dict) else []
        installed = [
            str(entry["name"])
            for entry in (raw_models or [])
            if isinstance(entry, dict) and entry.get("name")
        ]
        model_installed = self._model_is_installed(self._model, installed)

        if not model_installed:
            return ModelHealthStatus(
                status="unavailable",
                provider="ollama",
                model=self._model,
                model_installed=False,
                installed_models=installed,
                detail=f"Configured local model '{self._model}' is not pulled in Ollama.",
            )

        return ModelHealthStatus(
            status="reachable",
            provider="ollama",
            model=self._model,
            model_installed=True,
            installed_models=installed,
            detail=f"Local Ollama is running with '{self._model}' ready.",
        )

    async def chat_complete(
        self,
        *,
        messages: list[dict[str, str]],
        max_tokens: int,
        temperature: float,
    ) -> OllamaCompletion:
        """Execute a non-streaming /api/chat request against local Ollama."""
        body: dict[str, Any] = {
            "model": self._model,
            "messages": messages,
            "stream": False,
            "options": {
                "num_predict": max_tokens,
                "temperature": temperature,
            },
        }

        try:
            async with self._build_client() as client:
                response = await client.post("/api/chat", json=body)
        except httpx.TimeoutException as exc:
            raise ModelTimeoutError(
                "Local model generation exceeded the configured timeout."
            ) from exc
        except httpx.HTTPError as exc:
            raise ModelUnavailableError(
                "Unable to reach local Ollama service."
            ) from exc

        if response.status_code == 404:
            raise ModelUnavailableError(
                f"Configured local model '{self._model}' was not found in Ollama.",
                code="model_missing",
            )
        if response.status_code >= 400:
            raise ModelUnavailableError(
                f"Local Ollama rejected the chat request (HTTP {response.status_code})."
            )

        try:
            data = response.json()
        except ValueError as exc:
            raise ModelUnavailableError(
                "Local Ollama returned malformed JSON."
            ) from exc

        if isinstance(data, dict) and data.get("error"):
            raise ModelUnavailableError(str(data["error"]))

        msg = data.get("message") if isinstance(data, dict) else {}
        content = str(msg.get("content", "")) if isinstance(msg, dict) else ""
        return OllamaCompletion(
            text=content,
            done_reason=data.get("done_reason") if isinstance(data, dict) else None,
            prompt_tokens=data.get("prompt_eval_count") if isinstance(data, dict) else None,
            completion_tokens=data.get("eval_count") if isinstance(data, dict) else None,
        )

    async def chat_stream(
        self,
        *,
        messages: list[dict[str, str]],
        max_tokens: int,
        temperature: float,
    ) -> AsyncIterator[OllamaStreamChunk]:
        """Stream /api/chat NDJSON lines from local Ollama and yield parsed chunks."""
        body: dict[str, Any] = {
            "model": self._model,
            "messages": messages,
            "stream": True,
            "options": {
                "num_predict": max_tokens,
                "temperature": temperature,
            },
        }

        try:
            async with self._build_client() as client:
                async with client.stream("POST", "/api/chat", json=body) as response:
                    if response.status_code == 404:
                        raise ModelUnavailableError(
                            f"Configured local model '{self._model}' was not found in Ollama.",
                            code="model_missing",
                        )
                    if response.status_code >= 400:
                        code_num = response.status_code
                        raise ModelUnavailableError(
                            f"Local Ollama rejected the stream request (HTTP {code_num})."
                        )

                    async for line in response.aiter_lines():
                        stripped = line.strip()
                        if not stripped:
                            continue
                        try:
                            chunk = json.loads(stripped)
                        except json.JSONDecodeError as exc:
                            raise ModelUnavailableError(
                                "Received malformed stream chunk from local Ollama."
                            ) from exc

                        if not isinstance(chunk, dict):
                            continue
                        if chunk.get("error"):
                            raise ModelUnavailableError(str(chunk["error"]))

                        message = chunk.get("message")
                        delta = ""
                        if isinstance(message, dict) and message.get("content") is not None:
                            delta = str(message["content"])

                        done = bool(chunk.get("done", False))
                        yield OllamaStreamChunk(
                            delta_text=delta,
                            done=done,
                            done_reason=chunk.get("done_reason"),
                            prompt_tokens=chunk.get("prompt_eval_count"),
                            completion_tokens=chunk.get("eval_count"),
                        )
        except httpx.TimeoutException as exc:
            raise ModelTimeoutError(
                "Local model streaming exceeded the configured timeout."
            ) from exc
        except httpx.HTTPError as exc:
            raise ModelUnavailableError(
                "Connection to local Ollama failed during streaming."
            ) from exc
