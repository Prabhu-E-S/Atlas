"""Pydantic request and response contracts for Phase 11 Gmail & Google Calendar integration."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class GoogleClientConfigRequest(BaseModel):
    """OAuth 2.0 client configuration payload stored strictly in OS Credential Manager."""

    model_config = ConfigDict(extra="forbid")

    client_id: str = Field(min_length=10, max_length=256)
    client_secret: str | None = Field(default=None, max_length=256)
    redirect_uri: str | None = Field(default=None, max_length=512)


class GoogleOAuthStartRequest(BaseModel):
    """Request to start a PKCE read-only Google OAuth 2.0 authorization flow."""

    model_config = ConfigDict(extra="forbid")

    scopes: list[str] | None = Field(default=None, max_length=5)
    redirect_uri: str | None = Field(default=None, max_length=512)


class GoogleOAuthStartResponse(BaseModel):
    """PKCE authorization URL and public flow metadata (never returns verifier or secret)."""

    authorization_url: str
    state: str
    redirect_uri: str
    scopes: list[str]
    code_challenge_method: Literal["S256"] = "S256"
    expires_at: datetime


class GoogleOAuthCallbackRequest(BaseModel):
    """Authorization code submission to finish the PKCE OAuth exchange."""

    model_config = ConfigDict(extra="forbid")

    code: str = Field(min_length=4, max_length=2048)
    state: str = Field(min_length=8, max_length=256)
    redirect_uri: str | None = Field(default=None, max_length=512)


class GoogleSyncRequest(BaseModel):
    """Explicit user trigger to sync Gmail and/or Google Calendar read-only sources."""

    model_config = ConfigDict(extra="forbid")

    sync_gmail: bool = True
    sync_calendar: bool = True
    full_resync: bool = False
    max_messages: int | None = Field(default=None, ge=1, le=100)


class GoogleDisconnectRequest(BaseModel):
    """Explicit disconnect payload with optional removal of saved OAuth client config."""

    model_config = ConfigDict(extra="forbid")

    clear_client_config: bool = False


class GoogleStatusResponse(BaseModel):
    """Non-sensitive Google OAuth readiness, granted read-only scopes, and sync freshness."""

    connected: bool
    status: Literal["connected", "disconnected", "error", "stale"]
    client_configured: bool = False
    client_id_hint: str | None = None
    redirect_uri: str | None = None
    account_email: str | None = None
    auth_mode: str = "oauth_pkce_readonly"
    credential_hint: str | None = None
    credential_backend: str = "windows_credential_manager"
    granted_scopes: list[str] = Field(default_factory=list)
    token_expires_at: datetime | None = None
    gmail_cursor_present: bool = False
    calendar_cursor_present: bool = False
    synced_email_count: int = 0
    synced_event_count: int = 0
    pending_proposed_task_count: int = 0
    stale: bool = False
    last_validated_at: datetime | None = None
    last_synced_at: datetime | None = None
    last_error: str | None = None
    permissions_guidance: list[str] = Field(default_factory=list)


class GoogleEmailMessageRecord(BaseModel):
    """Normalized read-only Gmail message metadata and bounded excerpt."""

    source_record_id: UUID
    external_id: str
    thread_id: str | None = None
    subject: str
    sender: str
    recipients: list[str] = Field(default_factory=list)
    received_at: datetime | None = None
    snippet: str
    body_excerpt: str
    labels: list[str] = Field(default_factory=list)
    has_attachments: bool = False
    is_unread: bool = False
    linked_project_id: UUID | None = None
    linked_project_name: str | None = None
    suggested_project_id: UUID | None = None
    suggested_project_name: str | None = None
    match_reason: str | None = None
    html_url: str | None = None
    freshness_status: str = "current"


class GoogleEmailListResponse(BaseModel):
    """List of synced read-only Gmail messages."""

    items: list[GoogleEmailMessageRecord]
    total: int
    pending_proposed_count: int = 0


class ProposedTaskRecord(BaseModel):
    """Evidence-linked candidate task extracted from a synced Gmail message."""

    id: UUID
    source_record_id: UUID
    message_external_id: str
    subject: str
    proposed_title: str
    proposed_description: str | None = None
    suggested_due_at: datetime | None = None
    suggested_priority: Literal["low", "medium", "high", "urgent"] = "medium"
    suggested_project_id: UUID | None = None
    suggested_project_name: str | None = None
    match_reason: str | None = None
    confidence: float
    extraction_method: str
    evidence_excerpt: str
    status: Literal["pending", "confirmed", "dismissed"]
    confirmed_task_id: UUID | None = None
    created_at: datetime
    updated_at: datetime


class ProposedTaskListResponse(BaseModel):
    """List of candidate tasks awaiting explicit confirmation or resolved."""

    items: list[ProposedTaskRecord]
    total: int
    pending_count: int


class ConfirmProposedTaskRequest(BaseModel):
    """Explicit confirmation payload to promote a ProposedTask into a canonical Task."""

    model_config = ConfigDict(extra="forbid")

    title: str | None = Field(default=None, min_length=1, max_length=300)
    description: str | None = Field(default=None, max_length=4000)
    priority: Literal["low", "medium", "high", "urgent"] | None = None
    due_at: datetime | None = None
    project_id: UUID | None = None


class LinkProjectRequest(BaseModel):
    """Explicit user assignment linking an email or calendar event to an ATLAS Project."""

    model_config = ConfigDict(extra="forbid")

    project_id: UUID | None = None


class GoogleCalendarEventRecord(BaseModel):
    """Normalized Google Calendar event with timezone, all-day, recurrence, and conflict flags."""

    id: UUID
    source_record_id: UUID | None = None
    external_id: str
    title: str
    description: str | None = None
    start_at: datetime
    end_at: datetime
    timezone: str | None = None
    is_all_day: bool = False
    location: str | None = None
    html_url: str | None = None
    recurrence_rule: str | None = None
    status: str = "confirmed"
    attendees: list[str] = Field(default_factory=list)
    linked_project_id: UUID | None = None
    linked_project_name: str | None = None
    suggested_project_id: UUID | None = None
    suggested_project_name: str | None = None
    match_reason: str | None = None
    has_conflict: bool = False
    conflict_event_ids: list[UUID] = Field(default_factory=list)


class GoogleCalendarEventListResponse(BaseModel):
    """List of synced Google Calendar events ordered chronologically."""

    items: list[GoogleCalendarEventRecord]
    total: int
    conflict_count: int = 0


class GoogleSyncRunRecord(BaseModel):
    """Audit record for a Gmail or Google Calendar sync run."""

    id: UUID
    provider: str
    sync_scope: str | None = None
    status: Literal["running", "completed", "partial", "failed", "rate_limited"]
    sync_mode: str
    items_fetched: int
    items_upserted: int
    items_skipped: int
    items_removed: int = 0
    proposed_tasks_created: int = 0
    error_code: str | None = None
    error_detail: str | None = None
    started_at: datetime
    completed_at: datetime | None = None


class GoogleSyncExecutionResponse(BaseModel):
    """Combined result returned after an explicit Google sync request."""

    status: GoogleStatusResponse
    runs: list[GoogleSyncRunRecord] = Field(default_factory=list)
    proposed_tasks_created: int = 0
    warnings: list[str] = Field(default_factory=list)
    details: dict[str, Any] = Field(default_factory=dict)
