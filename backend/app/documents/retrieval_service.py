"""Hybrid document passage retrieval with explicit local exact-scan vector fallback."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import Literal
from uuid import UUID

from app.core.errors import AtlasAPIError, DatabaseUnavailableError
from app.database.engine import DatabaseManager
from app.documents.embedding_service import EmbeddingService
from app.repositories.documents import DocumentRepository
from app.schemas.documents import DocumentCitation, DocumentSearchResponse

_TOKEN_RE = re.compile(r"[A-Za-z0-9_]+")
_EXTENSION_ALIASES: dict[str, list[str]] = {
    "pdf": [".pdf"],
    ".pdf": [".pdf"],
    "docx": [".docx"],
    ".docx": [".docx"],
    "md": [".md", ".markdown"],
    ".md": [".md", ".markdown"],
    "markdown": [".md", ".markdown"],
    ".markdown": [".md", ".markdown"],
    "txt": [".txt"],
    ".txt": [".txt"],
}


def cosine_similarity(vec_a: list[float], vec_b: list[float]) -> float:
    """Compute exact cosine similarity between equal-dimension vectors."""
    if not vec_a or len(vec_a) != len(vec_b):
        return 0.0
    dot = sum(a * b for a, b in zip(vec_a, vec_b, strict=True))
    norm_a = math.sqrt(sum(a * a for a in vec_a))
    norm_b = math.sqrt(sum(b * b for b in vec_b))
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    return dot / (norm_a * norm_b)


def _tokenize(text: str) -> list[str]:
    return [tok.lower() for tok in _TOKEN_RE.findall(text) if len(tok) > 1]


def _lexical_score(query: str, *, text: str, heading: str | None) -> float:
    q_tokens = _tokenize(query)
    if not q_tokens:
        return 0.0
    haystack = text.lower()
    heading_low = (heading or "").lower()
    doc_tokens = set(_tokenize(haystack))
    matched = sum(1 for tok in q_tokens if tok in doc_tokens)
    coverage = matched / len(set(q_tokens))
    phrase_bonus = 0.25 if query.strip().lower() in haystack else 0.0
    heading_bonus = 0.15 if any(tok in heading_low for tok in q_tokens) else 0.0
    return min(1.0, round(coverage * 0.75 + phrase_bonus + heading_bonus, 4))


def _normalize_extensions(file_types: list[str]) -> list[str]:
    extensions: list[str] = []
    for raw in file_types:
        key = raw.strip().lower()
        mapped = _EXTENSION_ALIASES.get(key)
        if mapped:
            extensions.extend(mapped)
    return list(dict.fromkeys(extensions))


def _clip_excerpt(text: str, *, max_chars: int = 420) -> str:
    cleaned = " ".join(text.split())
    if len(cleaned) <= max_chars:
        return cleaned
    return f"{cleaned[: max_chars - 3].rstrip()}..."


@dataclass(slots=True)
class _ScoredRow:
    doc_id: UUID
    doc_title: str
    original_filename: str
    file_extension: str
    version_id: UUID
    chunk_id: UUID
    chunk_index: int
    source_location: str
    page_number: int | None
    heading: str | None
    paragraph_index: int | None
    excerpt: str
    score: float
    semantic_score: float
    lexical_score: float


class RetrievalService:
    """Executes filtered hybrid (semantic + lexical) retrieval over indexed chunks."""

    def __init__(
        self,
        *,
        db_manager: DatabaseManager,
        embedding_service: EmbeddingService,
    ) -> None:
        self._db = db_manager
        self._embedding_service = embedding_service

    def _ensure_ready(self) -> None:
        health = self._db.check_health()
        if health.status != "reachable" or not health.documents_schema_ready:
            raise DatabaseUnavailableError(health.detail)

    async def search(
        self,
        *,
        query: str,
        limit: int = 6,
        project_id: UUID | None = None,
        document_ids: list[UUID] | None = None,
        file_types: list[str] | None = None,
    ) -> DocumentSearchResponse:
        """Filter candidate chunks first, then score semantically + lexically."""
        cleaned_query = query.strip()
        if not cleaned_query:
            raise AtlasAPIError(
                code="invalid_query",
                message="Search query cannot be empty.",
                status_code=422,
            )

        self._ensure_ready()
        extensions = _normalize_extensions(file_types or [])
        with self._db.session_scope() as session:
            repo = DocumentRepository(session)
            candidates = repo.list_searchable_candidates(
                project_id=project_id,
                document_ids=document_ids,
                file_extensions=extensions,
            )
            snapshot = [
                (
                    doc.id,
                    doc.title,
                    doc.original_filename,
                    doc.file_extension,
                    chunk.document_version_id,
                    chunk.id,
                    chunk.chunk_index,
                    chunk.source_location,
                    chunk.page_number,
                    chunk.heading,
                    chunk.paragraph_index,
                    chunk.content,
                    emb.embedding_model if emb is not None else None,
                    emb.embedding_dimension if emb is not None else None,
                    list(emb.embedding_vector) if emb is not None else None,
                )
                for chunk, doc, emb in candidates
            ]

        backend: Literal["local_exact_scan", "pgvector"] = self._embedding_service.vector_backend
        active_model = self._embedding_service.model_name
        total_candidates = len(snapshot)

        if not snapshot:
            return DocumentSearchResponse(
                query=cleaned_query,
                search_mode="lexical_only",
                vector_backend=backend,
                embedding_model=active_model,
                embedding_dimension=None,
                total_candidates=0,
                warning="No active indexed documents match the selected filters.",
                matches=[],
            )

        matching_vecs = [row for row in snapshot if row[14] is not None and row[12] == active_model]
        query_vector: list[float] | None = None
        query_dim: int | None = None
        warning: str | None = None
        search_mode: Literal["hybrid", "lexical_only"] = "lexical_only"

        if matching_vecs:
            try:
                embedded = await self._embedding_service.embed_batch([cleaned_query], batch_size=1)
                if embedded and embedded[0]:
                    query_vector = embedded[0]
                    query_dim = len(query_vector)
                    search_mode = "hybrid"
            except AtlasAPIError as exc:
                warning = (
                    f"Semantic embedding unavailable ({exc.message}); "
                    "showing explicit lexical keyword matches only."
                )
        else:
            warning = (
                f"Chunks do not have embeddings for '{active_model}'; "
                "showing lexical keyword matches. Re-index documents once embedding model is ready."
            )

        scored: list[_ScoredRow] = []
        for row in snapshot:
            (
                doc_id,
                doc_title,
                orig_name,
                ext,
                version_id,
                chunk_id,
                chunk_idx,
                src_loc,
                page_no,
                heading,
                para_idx,
                content,
                emb_model,
                _emb_dim,
                emb_vec,
            ) = row
            lex = _lexical_score(cleaned_query, text=content, heading=heading)
            sem = 0.0
            if (
                query_vector is not None
                and emb_vec is not None
                and emb_model == active_model
                and len(emb_vec) == query_dim
            ):
                sem = max(0.0, round(cosine_similarity(query_vector, emb_vec), 4))

            if search_mode == "hybrid":
                combined = round((0.72 * sem) + (0.28 * lex), 4)
            else:
                combined = lex

            # Ignore pure-zero lexical matches when no semantic similarity exists.
            if combined <= 0.0 and lex <= 0.0:
                continue

            scored.append(
                _ScoredRow(
                    doc_id=doc_id,
                    doc_title=doc_title,
                    original_filename=orig_name,
                    file_extension=ext,
                    version_id=version_id,
                    chunk_id=chunk_id,
                    chunk_index=chunk_idx,
                    source_location=src_loc,
                    page_number=page_no,
                    heading=heading,
                    paragraph_index=para_idx,
                    excerpt=_clip_excerpt(content),
                    score=combined,
                    semantic_score=sem,
                    lexical_score=lex,
                )
            )

        scored.sort(key=lambda r: (-r.score, -r.lexical_score, r.chunk_index))
        top = scored[:limit]
        matches = [
            DocumentCitation(
                citation_label=f"Source {idx}",
                document_id=item.doc_id,
                document_title=item.doc_title,
                original_filename=item.original_filename,
                file_extension=item.file_extension,
                document_version_id=item.version_id,
                chunk_id=item.chunk_id,
                chunk_index=item.chunk_index,
                source_location=item.source_location,
                page_number=item.page_number,
                heading=item.heading,
                paragraph_index=item.paragraph_index,
                excerpt=item.excerpt,
                score=item.score,
                semantic_score=item.semantic_score,
                lexical_score=item.lexical_score,
            )
            for idx, item in enumerate(top, start=1)
        ]

        return DocumentSearchResponse(
            query=cleaned_query,
            search_mode=search_mode,
            vector_backend=backend,
            embedding_model=active_model,
            embedding_dimension=query_dim,
            total_candidates=total_candidates,
            warning=warning,
            matches=matches,
        )
