"""Pydantic request and response contracts for Phase 10 GitHub integration."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class GitHubConnectRequest(BaseModel):
    """Fine-grained read-only GitHub PAT configuration payload (never logged or returned)."""

    model_config = ConfigDict(extra="forbid")

    personal_access_token: str = Field(min_length=8, max_length=512)


class GitHubRepositorySelectionItem(BaseModel):
    """Single repository allow-list selection and optional project mapping."""

    model_config = ConfigDict(extra="forbid")

    repository_id: UUID
    is_selected: bool
    linked_project_id: UUID | None = None
    create_project_name: str | None = Field(default=None, max_length=200)


class GitHubRepositorySelectionRequest(BaseModel):
    """Batch repository allow-list and project mapping update."""

    model_config = ConfigDict(extra="forbid")

    items: list[GitHubRepositorySelectionItem] = Field(min_length=1, max_length=100)


class GitHubSyncRequest(BaseModel):
    """Explicit user trigger to sync allow-listed repositories."""

    model_config = ConfigDict(extra="forbid")

    repository_ids: list[UUID] = Field(default_factory=list, max_length=25)


class GitHubRepositoryRecord(BaseModel):
    """Tracked GitHub repository metadata, sync cursor, and local project mapping."""

    id: UUID
    full_name: str
    repo_external_id: str
    html_url: str
    default_branch: str | None = None
    description: str | None = None
    is_private: bool
    is_selected: bool
    linked_project_id: UUID | None = None
    linked_project_name: str | None = None
    sync_cursor_updated_at: datetime | None = None
    last_synced_at: datetime | None = None
    last_sync_status: Literal["idle", "ok", "stale", "error"]
    last_error: str | None = None
    open_issues_count: int = 0
    open_prs_count: int = 0
    recent_commits_count: int = 0


class GitHubRepositoryListResponse(BaseModel):
    """List of accessible/selected GitHub repositories."""

    items: list[GitHubRepositoryRecord]
    total: int
    selected_count: int


class GitHubSyncRunRecord(BaseModel):
    """Individual GitHub sync run ledger entry."""

    id: UUID
    provider: str
    repository_full_name: str | None = None
    status: Literal["running", "completed", "partial", "failed", "rate_limited"]
    sync_mode: str
    items_fetched: int
    items_upserted: int
    items_skipped: int
    cursor_before: datetime | None = None
    cursor_after: datetime | None = None
    error_code: str | None = None
    error_detail: str | None = None
    started_at: datetime
    completed_at: datetime | None = None


class GitHubSyncRunListResponse(BaseModel):
    """Paginated list of GitHub sync runs."""

    items: list[GitHubSyncRunRecord]
    total: int
    limit: int
    offset: int
    has_more: bool


class GitHubStatusResponse(BaseModel):
    """Non-sensitive GitHub integration readiness, credential storage hint, and freshness."""

    connected: bool
    status: Literal["connected", "disconnected", "error", "stale"]
    account_label: str | None = None
    auth_mode: str = "fine_grained_pat"
    credential_hint: str | None = None
    credential_backend: str = "windows_credential_manager"
    discovered_repo_count: int = 0
    selected_repo_count: int = 0
    synced_repo_count: int = 0
    stale: bool = False
    last_validated_at: datetime | None = None
    last_synced_at: datetime | None = None
    last_error: str | None = None
    permissions_guidance: list[str] = Field(default_factory=list)


class GitHubSyncedObjectSummary(BaseModel):
    """Synced GitHub issue, PR, commit, or repository record for Projects view."""

    object_type: str
    external_id: str
    repository_full_name: str
    title: str
    html_url: str | None = None
    state: str | None = None
    author: str | None = None
    freshness_status: str
    provider_updated_at: datetime | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class ProjectGitHubActivityResponse(BaseModel):
    """GitHub repositories and synced activity mapped to one ATLAS Project."""

    project_id: UUID
    repositories: list[GitHubRepositoryRecord]
    recent_items: list[GitHubSyncedObjectSummary]
    last_synced_at: datetime | None = None
    stale: bool = False
