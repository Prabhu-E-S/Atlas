"""Pydantic schemas for structured context, provenance, and knowledge records."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

EntityType = Literal[
    "project",
    "person",
    "task",
    "decision",
    "calendar_event",
    "source_record",
]
RecordType = Literal[
    "project",
    "person",
    "task",
    "decision",
    "calendar_event",
    "claim",
]
PredicateType = Literal[
    "belongs_to_project",
    "blocks",
    "depends_on",
    "mentions_person",
    "supports_decision",
    "linked_to_event",
]
ExtractionMethod = Literal[
    "manual",
    "provider_sync",
    "rule_extracted",
    "model_derived",
]
FreshnessStatus = Literal["current", "stale", "unavailable"]
ReviewStatus = Literal["clear", "conflicting", "needs_review"]
ProjectStatus = Literal["active", "paused", "completed", "archived"]
TaskStatus = Literal["todo", "in_progress", "blocked", "done", "cancelled"]
TaskPriority = Literal["low", "medium", "high", "urgent"]
DecisionStatus = Literal["active", "superseded", "conflicting", "needs_review"]


class EvidenceReference(BaseModel):
    """Typed provenance record tracing an entity or claim back to its source."""

    evidence_id: UUID
    source_record_id: UUID
    source_type: str
    external_id: str
    title: str | None = None
    uri: str | None = None
    observed_at: datetime
    source_updated_at: datetime | None = None
    freshness_status: FreshnessStatus
    excerpt_ref: str | None = None
    extraction_method: ExtractionMethod
    confidence: float | None = None
    is_derived: bool
    conflict_flag: bool


class EntityReference(BaseModel):
    """Bounded, provider-neutral representation of a domain entity (never raw ORM)."""

    entity_type: EntityType
    id: UUID
    title: str
    status: str
    summary: str | None = None
    review_status: ReviewStatus = "clear"
    conflict_note: str | None = None
    timestamp: datetime | None = None
    project_id: UUID | None = None
    metadata: dict[str, Any] | None = None


class RelationshipReference(BaseModel):
    """Controlled relationship edge between two domain entities."""

    id: UUID
    subject_type: EntityType
    subject_id: UUID
    predicate: PredicateType
    object_type: EntityType
    object_id: UUID
    confidence: float | None = None
    created_at: datetime


class ContextWarning(BaseModel):
    """Explicit surfacing of conflicting, stale, or derived/unverified evidence."""

    code: Literal[
        "conflict",
        "stale_evidence",
        "unavailable_evidence",
        "derived_fact",
    ]
    message: str
    record_type: str
    record_id: UUID


class ContextPackage(BaseModel):
    """Bounded context payload assembled deterministically for UI, API, and workflows."""

    query: str
    entities: list[EntityReference] = Field(default_factory=list)
    relationships: list[RelationshipReference] = Field(default_factory=list)
    evidence: list[EvidenceReference] = Field(default_factory=list)
    warnings: list[ContextWarning] = Field(default_factory=list)
    generated_at: datetime


class SourceRecordCreate(BaseModel):
    """Normalized source record input (no sensitive tokens permitted in metadata)."""

    model_config = ConfigDict(extra="forbid")

    source_type: str = Field(min_length=1, max_length=64)
    external_id: str = Field(min_length=1, max_length=255)
    uri: str | None = Field(default=None, max_length=1024)
    title: str | None = Field(default=None, max_length=300)
    content_hash: str | None = Field(default=None, max_length=128)
    source_updated_at: datetime | None = None
    freshness_status: FreshnessStatus = "current"
    metadata: dict[str, Any] | None = None


class SourceRecordResponse(BaseModel):
    """Normalized source record returned by API."""

    id: UUID
    source_type: str
    external_id: str
    uri: str | None = None
    title: str | None = None
    content_hash: str | None = None
    observed_at: datetime
    source_updated_at: datetime | None = None
    freshness_status: FreshnessStatus
    metadata: dict[str, Any] | None = None


class ProjectCreate(BaseModel):
    """Create a canonical project."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=4000)
    status: ProjectStatus = "active"
    start_date: date | None = None
    target_date: date | None = None
    source_record_id: UUID | None = None
    excerpt_ref: str | None = Field(default=None, max_length=500)
    extraction_method: ExtractionMethod = "manual"


class ProjectResponse(BaseModel):
    """Project summary with real task/decision/evidence counts."""

    id: UUID
    name: str
    description: str | None = None
    status: ProjectStatus
    start_date: date | None = None
    target_date: date | None = None
    review_status: ReviewStatus
    conflict_note: str | None = None
    created_at: datetime
    updated_at: datetime
    task_count: int = 0
    open_task_count: int = 0
    evidence: list[EvidenceReference] = Field(default_factory=list)


class ProjectListResponse(BaseModel):
    """Paginated list of projects."""

    items: list[ProjectResponse]
    total: int
    limit: int
    offset: int
    has_more: bool


class TaskCreate(BaseModel):
    """Create a task with optional project and source evidence link."""

    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=300)
    description: str | None = Field(default=None, max_length=4000)
    status: TaskStatus = "todo"
    priority: TaskPriority = "medium"
    due_at: datetime | None = None
    project_id: UUID | None = None
    source_record_id: UUID | None = None
    excerpt_ref: str | None = Field(default=None, max_length=500)
    extraction_method: ExtractionMethod = "manual"
    is_derived: bool = False
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    source_note: str | None = Field(default=None, max_length=500)


class TaskUpdate(BaseModel):
    """Update mutable task fields safely."""

    model_config = ConfigDict(extra="forbid")

    title: str | None = Field(default=None, min_length=1, max_length=300)
    description: str | None = Field(default=None, max_length=4000)
    status: TaskStatus | None = None
    priority: TaskPriority | None = None
    due_at: datetime | None = None
    project_id: UUID | None = None


class TaskResponse(BaseModel):
    """Task record accompanied by linked project title and provenance evidence."""

    id: UUID
    title: str
    description: str | None = None
    status: TaskStatus
    priority: TaskPriority
    due_at: datetime | None = None
    project_id: UUID | None = None
    project_name: str | None = None
    source_record_id: UUID | None = None
    review_status: ReviewStatus
    conflict_note: str | None = None
    created_at: datetime
    updated_at: datetime
    evidence: list[EvidenceReference] = Field(default_factory=list)


class TaskListResponse(BaseModel):
    """Paginated list of tasks with provenance."""

    items: list[TaskResponse]
    total: int
    limit: int
    offset: int
    has_more: bool


class DecisionCreate(BaseModel):
    """Create a decision record with provenance."""

    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=300)
    decision_text: str = Field(min_length=1, max_length=8000)
    project_id: UUID | None = None
    decided_at: datetime | None = None
    source_record_id: UUID | None = None
    excerpt_ref: str | None = Field(default=None, max_length=500)
    extraction_method: ExtractionMethod = "manual"
    is_derived: bool = False


class DecisionResponse(BaseModel):
    """Decision record preserving superseded lineage and evidence."""

    id: UUID
    title: str
    decision_text: str
    decided_at: datetime
    project_id: UUID | None = None
    status: DecisionStatus
    superseded_by_id: UUID | None = None
    conflict_note: str | None = None
    created_at: datetime
    updated_at: datetime
    evidence: list[EvidenceReference] = Field(default_factory=list)


class PersonCreate(BaseModel):
    """Create a person reference minimizing personal data."""

    model_config = ConfigDict(extra="forbid")

    display_name: str = Field(min_length=1, max_length=200)
    email_hash_or_local_ref: str | None = Field(default=None, max_length=255)
    notes: str | None = Field(default=None, max_length=2000)


class PersonResponse(BaseModel):
    """Person record response."""

    id: UUID
    display_name: str
    email_hash_or_local_ref: str | None = None
    notes: str | None = None
    created_at: datetime
    updated_at: datetime


class CalendarEventCreate(BaseModel):
    """Create a normalized calendar event record."""

    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=300)
    start_at: datetime
    end_at: datetime
    all_day: bool = False
    timezone_name: str = Field(default="Asia/Kolkata", max_length=64)
    external_id: str | None = Field(default=None, max_length=255)
    project_id: UUID | None = None
    source_record_id: UUID | None = None


class CalendarEventResponse(BaseModel):
    """Normalized calendar event returned by API."""

    id: UUID
    external_id: str | None = None
    title: str
    start_at: datetime
    end_at: datetime
    all_day: bool
    timezone_name: str
    project_id: UUID | None = None
    source_record_id: UUID | None = None
    created_at: datetime
    updated_at: datetime


class RelationshipCreate(BaseModel):
    """Create a controlled relationship between two existing entities."""

    model_config = ConfigDict(extra="forbid")

    subject_type: EntityType
    subject_id: UUID
    predicate: PredicateType
    object_type: EntityType
    object_id: UUID
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)


class EvidenceLinkCreate(BaseModel):
    """Attach supporting source evidence to a record."""

    model_config = ConfigDict(extra="forbid")

    record_type: RecordType
    record_id: UUID
    source_record_id: UUID
    excerpt_ref: str | None = Field(default=None, max_length=1000)
    extraction_method: ExtractionMethod = "manual"
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    is_derived: bool = False
    conflict_flag: bool = False


class ConflictReportRequest(BaseModel):
    """Record contradictory evidence without overwriting existing source truth."""

    model_config = ConfigDict(extra="forbid")

    record_type: Literal["project", "task", "decision"]
    record_id: UUID
    conflicting_source_record_id: UUID
    conflict_note: str = Field(min_length=1, max_length=1000)
    excerpt_ref: str | None = Field(default=None, max_length=1000)
    extraction_method: ExtractionMethod = "manual"


class SourceLookupResponse(BaseModel):
    """Source record plus all domain facts/entities linked to it."""

    source_record: SourceRecordResponse
    linked_evidence: list[EvidenceReference]
    linked_entities: list[EntityReference]
