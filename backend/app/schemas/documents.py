"""Pydantic DTOs for local document ingestion, indexing, hybrid search, and citations."""

from __future__ import annotations

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class DocumentCapabilityStatus(BaseModel):
    """Non-sensitive readiness status for document parsing, embeddings, and vector search."""

    schema_ready: bool
    embedding_status: Literal["reachable", "unavailable", "not_configured"]
    embedding_provider: str
    embedding_model: str
    embedding_model_installed: bool
    vector_backend: Literal["local_exact_scan", "pgvector"]
    supported_formats: list[str]
    max_file_bytes: int
    detail: str


class DocumentSummary(BaseModel):
    """Document metadata combined with its active version and indexing summary."""

    id: UUID
    title: str
    original_filename: str
    file_extension: str
    mime_type: str
    project_id: UUID | None = None
    project_name: str | None = None
    source_record_id: UUID | None = None
    status: Literal["active", "archived"]
    current_version_id: UUID | None = None
    version_number: int = 1
    extraction_status: str = "pending"
    embedding_status: str = "pending"
    page_count: int | None = None
    chunk_count: int = 0
    file_size_bytes: int = 0
    content_hash: str | None = None
    embedding_model: str | None = None
    embedding_dimension: int | None = None
    vector_backend: str | None = None
    imported_at: datetime | None = None
    created_at: datetime
    updated_at: datetime


class DocumentListResponse(BaseModel):
    """Paginated list of registered documents."""

    items: list[DocumentSummary]
    total: int
    limit: int
    offset: int
    has_more: bool


class DocumentChunkPreview(BaseModel):
    """Ordered passage preview from a document version with source location."""

    chunk_id: UUID
    chunk_index: int
    content: str
    page_number: int | None = None
    heading: str | None = None
    paragraph_index: int | None = None
    source_location: str
    has_embedding: bool = False
    embedding_model: str | None = None
    embedding_dimension: int | None = None
    is_stale: bool = False


class DocumentVersionSummary(BaseModel):
    """Version snapshot metadata for audit and staleness inspection."""

    id: UUID
    version_number: int
    content_hash: str
    file_size_bytes: int
    extraction_status: str
    parse_error: str | None = None
    embedding_status: str
    page_count: int | None = None
    is_current: bool
    imported_at: datetime


class DocumentDetailResponse(BaseModel):
    """Detailed document record, versions, and paginated extracted chunks."""

    document: DocumentSummary
    versions: list[DocumentVersionSummary]
    chunks: list[DocumentChunkPreview]
    total_chunks: int
    limit: int
    offset: int
    has_more: bool


class DocumentImportPathRequest(BaseModel):
    """Explicit import request for a user-selected file within configured import roots."""

    model_config = ConfigDict(extra="forbid")

    file_path: str = Field(min_length=1, max_length=1024)
    title: str | None = Field(default=None, max_length=300)
    project_id: UUID | None = None
    document_id: UUID | None = None


class DocumentSearchRequest(BaseModel):
    """Filtered hybrid semantic/keyword retrieval request."""

    model_config = ConfigDict(extra="forbid")

    query: str = Field(min_length=1, max_length=1000)
    limit: int = Field(default=6, ge=1, le=20)
    project_id: UUID | None = None
    document_ids: list[UUID] = Field(default_factory=list, max_length=20)
    file_types: list[str] = Field(default_factory=list, max_length=5)


class DocumentCitation(BaseModel):
    """Verifiable passage match linking back to exact document, version, and location."""

    citation_label: str
    document_id: UUID
    document_title: str
    original_filename: str
    file_extension: str
    document_version_id: UUID
    chunk_id: UUID
    chunk_index: int
    source_location: str
    page_number: int | None = None
    heading: str | None = None
    paragraph_index: int | None = None
    excerpt: str
    score: float
    semantic_score: float
    lexical_score: float


class DocumentSearchResponse(BaseModel):
    """Ranked passage retrieval results reporting exact vector backend and mode."""

    query: str
    search_mode: Literal["hybrid", "lexical_only"]
    vector_backend: Literal["local_exact_scan", "pgvector"]
    embedding_model: str | None = None
    embedding_dimension: int | None = None
    total_candidates: int
    warning: str | None = None
    matches: list[DocumentCitation]


class DocumentAskRequest(BaseModel):
    """Question request answered locally with grounded citations from retrieved chunks."""

    model_config = ConfigDict(extra="forbid")

    question: str = Field(min_length=1, max_length=4000)
    limit: int = Field(default=5, ge=1, le=12)
    project_id: UUID | None = None
    document_ids: list[UUID] = Field(default_factory=list, max_length=20)


class DocumentAskResponse(BaseModel):
    """Grounded response separating model synthesis from retrieved verbatim citations."""

    question: str
    synthesis: str
    model: str
    duration_ms: int
    search_mode: Literal["hybrid", "lexical_only"]
    vector_backend: Literal["local_exact_scan", "pgvector"]
    citations: list[DocumentCitation]
    warning: str | None = None


class DeleteDocumentResponse(BaseModel):
    """Confirmation payload after deleting a document and derived indexes."""

    deleted: bool = True
    document_id: UUID
