"""Versioned /api/v1/integrations/github endpoints (strictly read-only)."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, Query

from app.api.deps import get_github_sync_service
from app.integrations.github.sync import GitHubSyncService
from app.schemas.integrations import (
    GitHubConnectRequest,
    GitHubRepositoryListResponse,
    GitHubRepositorySelectionRequest,
    GitHubStatusResponse,
    GitHubSyncRequest,
    GitHubSyncRunListResponse,
    GitHubSyncRunRecord,
    ProjectGitHubActivityResponse,
)

router = APIRouter(prefix="/integrations/github", tags=["integrations"])


@router.get("/status", response_model=GitHubStatusResponse)
def get_github_status(
    github_service: GitHubSyncService = Depends(get_github_sync_service),  # noqa: B008
) -> GitHubStatusResponse:
    """Return non-sensitive GitHub connection, credential storage hint, and freshness state."""
    return github_service.get_status()


@router.post("/connect", response_model=GitHubStatusResponse)
async def connect_github(
    payload: GitHubConnectRequest,
    github_service: GitHubSyncService = Depends(get_github_sync_service),  # noqa: B008
) -> GitHubStatusResponse:
    """Validate fine-grained read-only GitHub PAT, save to OS vault, and discover repositories."""
    return await github_service.connect_pat(payload.personal_access_token)


@router.post("/disconnect", response_model=GitHubStatusResponse)
def disconnect_github(
    github_service: GitHubSyncService = Depends(get_github_sync_service),  # noqa: B008
) -> GitHubStatusResponse:
    """Remove stored GitHub PAT cleanly and disconnect integration."""
    return github_service.disconnect()


@router.get("/repositories", response_model=GitHubRepositoryListResponse)
def list_github_repositories(
    selected_only: bool = Query(default=False),
    github_service: GitHubSyncService = Depends(get_github_sync_service),  # noqa: B008
) -> GitHubRepositoryListResponse:
    """List discovered or selected GitHub repositories and their local project mappings."""
    return github_service.list_repositories(selected_only=selected_only)


@router.put("/repositories/selection", response_model=GitHubRepositoryListResponse)
def update_github_repository_selection(
    payload: GitHubRepositorySelectionRequest,
    github_service: GitHubSyncService = Depends(get_github_sync_service),  # noqa: B008
) -> GitHubRepositoryListResponse:
    """Update explicit repository allow-list selection and ATLAS Project mappings."""
    return github_service.update_repository_selection(payload)


@router.post("/sync", response_model=list[GitHubSyncRunRecord])
async def sync_github_repositories(
    payload: GitHubSyncRequest | None = None,
    github_service: GitHubSyncService = Depends(get_github_sync_service),  # noqa: B008
) -> list[GitHubSyncRunRecord]:
    """Run incremental read-only sync for allow-listed GitHub repositories."""
    repo_ids = payload.repository_ids if payload is not None else []
    return await github_service.sync_selected(repository_ids=repo_ids or None)


@router.get("/sync-runs", response_model=GitHubSyncRunListResponse)
def list_github_sync_runs(
    limit: int = Query(default=20, ge=1, le=50),
    offset: int = Query(default=0, ge=0),
    github_service: GitHubSyncService = Depends(get_github_sync_service),  # noqa: B008
) -> GitHubSyncRunListResponse:
    """Inspect historical GitHub synchronization runs and errors."""
    return github_service.list_sync_runs(limit=limit, offset=offset)


@router.get("/projects/{project_id}/activity", response_model=ProjectGitHubActivityResponse)
def get_project_github_activity(
    project_id: UUID,
    github_service: GitHubSyncService = Depends(get_github_sync_service),  # noqa: B008
) -> ProjectGitHubActivityResponse:
    """Return synced GitHub repositories and recent issues/PRs/commits linked to one project."""
    return github_service.get_project_github_activity(project_id)
