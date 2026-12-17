"""Projects and project-scoped structured context endpoints."""

from uuid import UUID

from fastapi import APIRouter, Depends, Query, status

from app.api.deps import get_context_service
from app.memory.context_service import ContextService
from app.schemas.context import (
    ContextPackage,
    ProjectCreate,
    ProjectListResponse,
    ProjectResponse,
)

router = APIRouter(prefix="/projects", tags=["projects"])


@router.get("", response_model=ProjectListResponse)
def list_projects(
    limit: int = Query(default=20, ge=1, le=50),
    offset: int = Query(default=0, ge=0),
    context_service: ContextService = Depends(get_context_service),  # noqa: B008
) -> ProjectListResponse:
    """List projects with real task counts and provenance evidence."""
    return context_service.list_projects(limit=limit, offset=offset)


@router.post("", response_model=ProjectResponse, status_code=status.HTTP_201_CREATED)
def create_project(
    payload: ProjectCreate,
    context_service: ContextService = Depends(get_context_service),  # noqa: B008
) -> ProjectResponse:
    """Create a canonical project with optional source evidence link."""
    return context_service.create_project(payload)


@router.get("/{project_id}/context", response_model=ContextPackage)
def get_project_context(
    project_id: UUID,
    max_items: int = Query(default=20, ge=1, le=25),
    context_service: ContextService = Depends(get_context_service),  # noqa: B008
) -> ContextPackage:
    """Return bounded structured context, relationships, evidence, and warnings."""
    return context_service.get_project_context(project_id, max_items=max_items)
