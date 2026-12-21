"""Versioned /api/v1/search global cross-source search endpoint."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query

from app.api.deps import get_db_manager, get_retrieval_service
from app.database.engine import DatabaseManager
from app.documents.retrieval_service import RetrievalService
from app.services.global_search import (
    GlobalSearchResponse,
    GlobalSearchService,
    SearchSourceType,
)

router = APIRouter(prefix="/search", tags=["search"])


@router.get("", response_model=GlobalSearchResponse)
async def global_search(
    q: Annotated[str, Query(min_length=1, max_length=300)],
    source_type: SearchSourceType | None = None,
    limit: int = Query(default=20, ge=1, le=50),
    db_manager: DatabaseManager = Depends(get_db_manager),  # noqa: B008
    retrieval_service: RetrievalService = Depends(get_retrieval_service),  # noqa: B008
) -> GlobalSearchResponse:
    """Query structured entities and local documents separately and return merged hits."""
    service = GlobalSearchService(
        db_manager=db_manager,
        retrieval_service=retrieval_service,
    )
    return await service.search(query=q, source_type=source_type, limit=limit)
