"""Schemas for scheduled jobs, job runs, briefings, and deadline scans."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

JobType = Literal[
    "github_sync",
    "gmail_sync",
    "calendar_sync",
    "daily_briefing",
    "weekly_review",
    "deadline_scan",
    "integration_health_check",
]


class ScheduledJobCreate(BaseModel):
    """Create a scheduled job definition."""

    model_config = ConfigDict(extra="forbid")

    job_type: JobType
    schedule_expression: str = Field(min_length=1, max_length=64)
    timezone: str = "Asia/Kolkata"
    enabled: bool = True
    configuration: dict[str, Any] | None = None


class ScheduledJobUpdate(BaseModel):
    """Partial update of a scheduled job definition."""

    model_config = ConfigDict(extra="forbid")

    schedule_expression: str | None = Field(default=None, min_length=1, max_length=64)
    timezone: str | None = None
    enabled: bool | None = None
    configuration: dict[str, Any] | None = None


class ScheduledJobResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    """Scheduled job record returned by API."""

    id: UUID
    job_key: str
    job_type: JobType
    schedule_expression: str
    timezone: str
    enabled: bool
    configuration: dict[str, Any] | None
    last_run_at: datetime | None
    next_run_at: datetime | None
    created_at: datetime
    updated_at: datetime


class ScheduledJobListResponse(BaseModel):
    """Paginated list of scheduled jobs."""

    items: list[ScheduledJobResponse]
    total: int
    limit: int
    offset: int
    has_more: bool


class JobRunResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    """Scheduled job execution record returned by API."""

    id: UUID
    job_id: UUID
    run_key: str
    result: dict[str, Any] | None = None
    status: str
    attempt_count: int
    started_at: datetime | None
    completed_at: datetime | None
    duration_ms: int | None
    last_error: str | None
    next_attempt_at: datetime | None
    created_at: datetime


class JobRunListResponse(BaseModel):
    """Paginated list of scheduled job runs."""

    items: list[JobRunResponse]
    total: int
    limit: int
    offset: int
    has_more: bool


class BriefingItem(BaseModel):
    """One bounded briefing entry with provenance references."""

    title: str
    summary: str
    source_refs: list[str]


class BriefingSection(BaseModel):
    """A titled group of briefing entries."""

    title: str
    items: list[BriefingItem]


class Briefing(BaseModel):
    """A generated briefing for a kind (daily or weekly)."""

    kind: Literal["daily", "weekly"]
    generated_at: datetime
    sections: list[BriefingSection]


class DeadlineEntry(BaseModel):
    """A deadline derived from a task or calendar event."""

    target_type: Literal["task", "calendar_event"]
    target_id: UUID
    title: str
    due_at: datetime | None
    status: Literal["overdue", "due_soon", "upcoming", "conflict"]
    source_refs: list[str]


class DeadlineScanResult(BaseModel):
    """Result of a deadline scan."""

    generated_at: datetime
    horizon_days: int
    entries: list[DeadlineEntry]
