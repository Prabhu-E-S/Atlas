"""Versioned /api/v1/documents endpoints for ingestion, search, preview, re-index, and RAG."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, Query, Request, UploadFile, status

from app.api.deps import get_document_service, get_model_service, get_retrieval_service
from app.core.errors import resolve_request_id
from app.documents.document_service import DocumentService
from app.documents.retrieval_service import RetrievalService
from app.schemas.documents import (
    DeleteDocumentResponse,
    DocumentAskRequest,
    DocumentAskResponse,
    DocumentCapabilityStatus,
    DocumentDetailResponse,
    DocumentImportPathRequest,
    DocumentListResponse,
    DocumentSearchRequest,
    DocumentSearchResponse,
)
from app.services.model_service import ModelService

router = APIRouter(prefix="/documents", tags=["documents"])


@router.get("/capabilities", response_model=DocumentCapabilityStatus)
async def get_document_capabilities(
    document_service: DocumentService = Depends(get_document_service),  # noqa: B008
) -> DocumentCapabilityStatus:
    """Return local parser, embedding model, and explicit vector-backend readiness."""
    return await document_service.get_capabilities()


@router.get("", response_model=DocumentListResponse)
def list_documents(
    project_id: UUID | None = Query(default=None),  # noqa: B008
    limit: int = Query(default=30, ge=1, le=50),
    offset: int = Query(default=0, ge=0),
    document_service: DocumentService = Depends(get_document_service),  # noqa: B008
) -> DocumentListResponse:
    """Return paginated imported local documents with active version summary."""
    return document_service.list_documents(
        project_id=project_id,
        limit=limit,
        offset=offset,
    )


@router.post(
    "/upload",
    response_model=DocumentDetailResponse,
    status_code=status.HTTP_201_CREATED,
)
async def upload_document(
    file: UploadFile = File(...),  # noqa: B008
    title: str | None = Form(default=None),  # noqa: B008
    project_id: UUID | None = Form(default=None),  # noqa: B008
    document_id: UUID | None = Form(default=None),  # noqa: B008
    document_service: DocumentService = Depends(get_document_service),  # noqa: B008
) -> DocumentDetailResponse:
    """Upload a user-selected PDF, DOCX, Markdown, or TXT file into local ATLAS storage."""
    raw_bytes = await file.read()
    filename = file.filename or "document.txt"
    return await document_service.ingest_bytes(
        filename=filename,
        raw_bytes=raw_bytes,
        title=title,
        project_id=project_id,
        document_id=document_id,
    )


@router.post(
    "/import-path",
    response_model=DocumentDetailResponse,
    status_code=status.HTTP_201_CREATED,
)
async def import_local_document_path(
    payload: DocumentImportPathRequest,
    document_service: DocumentService = Depends(get_document_service),  # noqa: B008
) -> DocumentDetailResponse:
    """Import a file from an explicitly allowlisted local directory."""
    return await document_service.import_local_path(
        file_path=payload.file_path,
        title=payload.title,
        project_id=payload.project_id,
        document_id=payload.document_id,
    )


@router.post("/search", response_model=DocumentSearchResponse)
async def search_documents(
    payload: DocumentSearchRequest,
    retrieval_service: RetrievalService = Depends(get_retrieval_service),  # noqa: B008
) -> DocumentSearchResponse:
    """Filter active documents and return ranked passage matches with citations."""
    return await retrieval_service.search(
        query=payload.query,
        limit=payload.limit,
        project_id=payload.project_id,
        document_ids=payload.document_ids,
        file_types=payload.file_types,
    )


@router.post("/ask", response_model=DocumentAskResponse)
async def ask_documents(
    payload: DocumentAskRequest,
    request: Request,
    document_service: DocumentService = Depends(get_document_service),  # noqa: B008
    model_service: ModelService = Depends(get_model_service),  # noqa: B008
) -> DocumentAskResponse:
    """Answer a question locally with grounded document citations and verbatim excerpts."""
    return await document_service.ask_with_citations(
        request_id=resolve_request_id(request),
        question=payload.question,
        limit=payload.limit,
        project_id=payload.project_id,
        document_ids=payload.document_ids,
        model_service=model_service,
    )


@router.get("/{document_id}", response_model=DocumentDetailResponse)
def get_document_detail(
    document_id: UUID,
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    document_service: DocumentService = Depends(get_document_service),  # noqa: B008
) -> DocumentDetailResponse:
    """Return document metadata, version history, and paginated extracted chunks."""
    return document_service.get_document_detail(
        document_id=document_id,
        limit=limit,
        offset=offset,
    )


@router.post("/{document_id}/reindex", response_model=DocumentDetailResponse)
async def reindex_document(
    document_id: UUID,
    document_service: DocumentService = Depends(get_document_service),  # noqa: B008
) -> DocumentDetailResponse:
    """Rebuild local vector embeddings for the current version of a document."""
    return await document_service.reindex_document(document_id=document_id)


@router.delete("/{document_id}", response_model=DeleteDocumentResponse)
def delete_document(
    document_id: UUID,
    document_service: DocumentService = Depends(get_document_service),  # noqa: B008
) -> DeleteDocumentResponse:
    """Delete a local document, stored versions, chunks, embeddings, and source record."""
    return document_service.delete_document(document_id=document_id)
