"""Task endpoints backed by ContextService and provenance links."""

from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, status

from app.api.deps import get_context_service
from app.memory.context_service import ContextService
from app.schemas.context import (
    ReviewStatus,
    TaskCreate,
    TaskListResponse,
    TaskResponse,
    TaskStatus,
    TaskUpdate,
)

router = APIRouter(prefix="/tasks", tags=["tasks"])


@router.get("", response_model=TaskListResponse)
def list_tasks(
    project_id: UUID | None = None,
    status_filter: Annotated[TaskStatus | None, Query(alias="status")] = None,
    review_status: ReviewStatus | None = None,
    due_after: datetime | None = None,
    due_before: datetime | None = None,
    limit: int = Query(default=25, ge=1, le=50),
    offset: int = Query(default=0, ge=0),
    context_service: ContextService = Depends(get_context_service),  # noqa: B008
) -> TaskListResponse:
    """List tasks with optional project/status/period filters and evidence references."""
    return context_service.list_tasks(
        project_id=project_id,
        status=status_filter,
        review_status=review_status,
        due_after=due_after,
        due_before=due_before,
        limit=limit,
        offset=offset,
    )


@router.post("", response_model=TaskResponse, status_code=status.HTTP_201_CREATED)
def create_task(
    payload: TaskCreate,
    context_service: ContextService = Depends(get_context_service),  # noqa: B008
) -> TaskResponse:
    """Create a task with optional project and source evidence linkage."""
    return context_service.create_task(payload)


@router.patch("/{task_id}", response_model=TaskResponse)
def update_task(
    task_id: UUID,
    payload: TaskUpdate,
    context_service: ContextService = Depends(get_context_service),  # noqa: B008
) -> TaskResponse:
    """Update task fields while preserving existing source provenance."""
    return context_service.update_task(task_id, payload)
