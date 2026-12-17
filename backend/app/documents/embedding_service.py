"""Local-only embedding provider interface and Ollama /api/embed implementation."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, Protocol

import httpx

from app.core.config import Settings
from app.core.errors import ModelTimeoutError, ModelUnavailableError
from app.integrations.ollama.client import OllamaClient, validate_loopback_ollama_url


@dataclass(slots=True)
class EmbeddingHealthStatus:
    """Non-sensitive readiness status for local embeddings and vector search."""

    status: Literal["reachable", "unavailable", "not_configured"]
    provider: str
    model: str
    model_installed: bool
    vector_backend: Literal["local_exact_scan", "pgvector"]
    detail: str


class EmbeddingProvider(Protocol):
    """Abstract interface for generating local embeddings."""

    @property
    def model_name(self) -> str: ...

    async def check_health(self) -> EmbeddingHealthStatus: ...

    async def embed_texts(self, texts: list[str]) -> list[list[float]]: ...


class OllamaEmbeddingProvider:
    """Ollama /api/embed implementation strictly constrained to loopback URLs."""

    def __init__(
        self,
        *,
        base_url: str | None,
        model: str,
        timeout_seconds: float = 120.0,
        connect_timeout_seconds: float = 5.0,
        vector_backend: Literal["local_exact_scan", "pgvector"] = "local_exact_scan",
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._raw_base_url = base_url
        self._model = model
        self._timeout_seconds = timeout_seconds
        self._connect_timeout_seconds = connect_timeout_seconds
        self._vector_backend = vector_backend
        self._transport = transport

    @property
    def model_name(self) -> str:
        return self._model

    def _resolved_base_url(self) -> str:
        if not self._raw_base_url:
            raise ModelUnavailableError(
                "Local Ollama URL is not configured for embeddings.",
                code="embedding_not_configured",
            )
        return validate_loopback_ollama_url(self._raw_base_url)

    def _build_client(self) -> httpx.AsyncClient:
        timeout = httpx.Timeout(
            connect=self._connect_timeout_seconds,
            read=self._timeout_seconds,
            write=10.0,
            pool=5.0,
        )
        return httpx.AsyncClient(
            base_url=self._resolved_base_url(),
            timeout=timeout,
            transport=self._transport,
        )

    async def check_health(self) -> EmbeddingHealthStatus:
        """Check whether local Ollama is online and the embedding model is installed."""
        if not self._raw_base_url:
            return EmbeddingHealthStatus(
                status="not_configured",
                provider="ollama",
                model=self._model,
                model_installed=False,
                vector_backend=self._vector_backend,
                detail="Local Ollama endpoint is not configured.",
            )

        try:
            async with self._build_client() as client:
                response = await client.get("/api/tags")
        except ModelUnavailableError as exc:
            return EmbeddingHealthStatus(
                status="unavailable",
                provider="ollama",
                model=self._model,
                model_installed=False,
                vector_backend=self._vector_backend,
                detail=exc.message,
            )
        except httpx.TimeoutException:
            return EmbeddingHealthStatus(
                status="unavailable",
                provider="ollama",
                model=self._model,
                model_installed=False,
                vector_backend=self._vector_backend,
                detail="Local Ollama embedding health check timed out.",
            )
        except httpx.HTTPError:
            return EmbeddingHealthStatus(
                status="unavailable",
                provider="ollama",
                model=self._model,
                model_installed=False,
                vector_backend=self._vector_backend,
                detail="Local Ollama service is offline or unreachable.",
            )

        if response.status_code != 200:
            return EmbeddingHealthStatus(
                status="unavailable",
                provider="ollama",
                model=self._model,
                model_installed=False,
                vector_backend=self._vector_backend,
                detail=f"Local Ollama returned HTTP {response.status_code} on /api/tags.",
            )

        payload = response.json()
        installed = [
            str(m.get("name"))
            for m in payload.get("models", [])
            if isinstance(m, dict) and m.get("name")
        ]
        if not OllamaClient._model_is_installed(self._model, installed):
            return EmbeddingHealthStatus(
                status="unavailable",
                provider="ollama",
                model=self._model,
                model_installed=False,
                vector_backend=self._vector_backend,
                detail=(
                    f"Embedding model '{self._model}' is not installed in Ollama. "
                    f"Run 'ollama pull {self._model}'."
                ),
            )

        return EmbeddingHealthStatus(
            status="reachable",
            provider="ollama",
            model=self._model,
            model_installed=True,
            vector_backend=self._vector_backend,
            detail=(
                f"Local embedding model '{self._model}' ready "
                f"(vector store: {self._vector_backend})."
            ),
        )

    async def embed_texts(self, texts: list[str]) -> list[list[float]]:
        """Generate dense float vectors for one or more text segments locally."""
        if not texts:
            return []

        try:
            async with self._build_client() as client:
                response = await client.post(
                    "/api/embed",
                    json={"model": self._model, "input": texts},
                )
        except ModelUnavailableError:
            raise
        except httpx.TimeoutException as exc:
            raise ModelTimeoutError("Local Ollama embedding request timed out.") from exc
        except httpx.HTTPError as exc:
            raise ModelUnavailableError(
                "Local Ollama service refused embedding connection."
            ) from exc

        if response.status_code != 200:
            err_msg = "Failed to generate embeddings from local Ollama."
            try:
                err_body = response.json()
                if isinstance(err_body, dict) and err_body.get("error"):
                    err_msg = str(err_body["error"])
            except Exception:
                pass
            raise ModelUnavailableError(err_msg, code="embedding_failed")

        payload = response.json()
        raw_embeddings = payload.get("embeddings")
        if not isinstance(raw_embeddings, list) or len(raw_embeddings) != len(texts):
            raise ModelUnavailableError(
                "Local embedding provider returned an unexpected vector count.",
                code="embedding_invalid_response",
            )

        parsed: list[list[float]] = []
        expected_dim: int | None = None
        for vec in raw_embeddings:
            if not isinstance(vec, list) or not vec:
                raise ModelUnavailableError(
                    "Local embedding provider returned an empty embedding vector.",
                    code="embedding_invalid_response",
                )
            floats = [float(x) for x in vec]
            if expected_dim is None:
                expected_dim = len(floats)
            elif len(floats) != expected_dim:
                raise ModelUnavailableError(
                    "Inconsistent embedding dimensions returned by provider.",
                    code="embedding_dimension_mismatch",
                )
            parsed.append(floats)
        return parsed


class EmbeddingService:
    """Coordinates local embedding generation and reports explicit vector backend."""

    def __init__(
        self,
        *,
        provider: EmbeddingProvider,
        vector_backend: Literal["local_exact_scan", "pgvector"] = "local_exact_scan",
    ) -> None:
        self._provider = provider
        self._vector_backend = vector_backend

    @classmethod
    def from_settings(
        cls,
        settings: Settings,
        *,
        vector_backend: Literal["local_exact_scan", "pgvector"] = "local_exact_scan",
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> EmbeddingService:
        """Build default local Ollama EmbeddingService from backend settings."""
        provider = OllamaEmbeddingProvider(
            base_url=settings.ollama_base_url,
            model=settings.ollama_embed_model,
            timeout_seconds=settings.ollama_timeout_seconds,
            connect_timeout_seconds=settings.ollama_connect_timeout_seconds,
            vector_backend=vector_backend,
            transport=transport,
        )
        return cls(provider=provider, vector_backend=vector_backend)

    @property
    def model_name(self) -> str:
        return self._provider.model_name

    @property
    def vector_backend(self) -> Literal["local_exact_scan", "pgvector"]:
        return self._vector_backend

    async def health(self) -> EmbeddingHealthStatus:
        return await self._provider.check_health()

    async def embed_batch(self, texts: list[str], *, batch_size: int = 16) -> list[list[float]]:
        """Embed text items in deterministic batches via the active local provider."""
        if not texts:
            return []
        all_vectors: list[list[float]] = []
        for idx in range(0, len(texts), batch_size):
            batch = texts[idx : idx + batch_size]
            vectors = await self._provider.embed_texts(batch)
            all_vectors.extend(vectors)
        return all_vectors
