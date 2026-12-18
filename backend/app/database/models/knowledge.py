"""SQLAlchemy ORM models for structured knowledge entities, sources, and relationships."""

from __future__ import annotations

from datetime import UTC, date, datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    String,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base


def _utc_now() -> datetime:
    return datetime.now(UTC)


class SourceRecord(Base):
    """Normalized evidence envelope for documents and external/manual sources."""

    __tablename__ = "source_records"
    __table_args__ = (
        UniqueConstraint("source_type", "external_id", name="type_external_id"),
        CheckConstraint(
            "freshness_status IN ('current', 'stale', 'unavailable')",
            name="freshness_valid",
        ),
        Index("ix_source_records_type_observed", "source_type", "observed_at"),
        Index("ix_source_records_source_updated", "source_updated_at"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    source_type: Mapped[str] = mapped_column(String(64), nullable=False)
    external_id: Mapped[str] = mapped_column(String(255), nullable=False)
    uri: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    title: Mapped[str | None] = mapped_column(String(300), nullable=True)
    content_hash: Mapped[str | None] = mapped_column(String(128), nullable=True)
    observed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now
    )
    source_updated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    freshness_status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="current"
    )
    metadata_json: Mapped[dict[str, Any] | None] = mapped_column(
        "metadata", JSON, nullable=True
    )


class Project(Base):
    """Canonical project record linking repositories, tasks, decisions, and events."""

    __tablename__ = "projects"
    __table_args__ = (
        CheckConstraint(
            "status IN ('active', 'paused', 'completed', 'archived')",
            name="status_valid",
        ),
        CheckConstraint(
            "review_status IN ('clear', 'conflicting', 'needs_review')",
            name="review_status_valid",
        ),
        Index("ix_projects_status_target", "status", "target_date"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="active")
    start_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    target_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    review_status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="clear"
    )
    conflict_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now, onupdate=_utc_now
    )

    tasks: Mapped[list[Task]] = relationship(back_populates="project")
    decisions: Mapped[list[Decision]] = relationship(back_populates="project")


class Person(Base):
    """Person referenced in records with minimized personal data."""

    __tablename__ = "people"
    __table_args__ = (
        UniqueConstraint("email_hash_or_local_ref", name="email_or_ref"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    display_name: Mapped[str] = mapped_column(String(200), nullable=False)
    email_hash_or_local_ref: Mapped[str | None] = mapped_column(String(255), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now, onupdate=_utc_now
    )


class Task(Base):
    """Actionable commitment linked to an optional project and source evidence."""

    __tablename__ = "tasks"
    __table_args__ = (
        CheckConstraint(
            "status IN ('todo', 'in_progress', 'blocked', 'done', 'cancelled')",
            name="status_valid",
        ),
        CheckConstraint(
            "priority IN ('low', 'medium', 'high', 'urgent')",
            name="priority_valid",
        ),
        CheckConstraint(
            "review_status IN ('clear', 'conflicting', 'needs_review')",
            name="review_status_valid",
        ),
        Index("ix_tasks_status_due", "status", "due_at"),
        Index("ix_tasks_project_status", "project_id", "status"),
        Index("ix_tasks_source_record", "source_record_id"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="todo")
    priority: Mapped[str] = mapped_column(String(32), nullable=False, default="medium")
    due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    project_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("projects.id", ondelete="SET NULL"),
        nullable=True,
    )
    source_record_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("source_records.id", ondelete="SET NULL"),
        nullable=True,
    )
    review_status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="clear"
    )
    conflict_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now, onupdate=_utc_now
    )

    project: Mapped[Project | None] = relationship(back_populates="tasks")
    source_record: Mapped[SourceRecord | None] = relationship()


class Decision(Base):
    """Decision record preserving historical superseded entries rather than overwriting."""

    __tablename__ = "decisions"
    __table_args__ = (
        CheckConstraint(
            "status IN ('active', 'superseded', 'conflicting', 'needs_review')",
            name="status_valid",
        ),
        Index("ix_decisions_project_status", "project_id", "status", "decided_at"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    decision_text: Mapped[str] = mapped_column(Text, nullable=False)
    decided_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now
    )
    project_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("projects.id", ondelete="SET NULL"),
        nullable=True,
    )
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="active")
    superseded_by_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("decisions.id", ondelete="SET NULL"),
        nullable=True,
    )
    conflict_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now, onupdate=_utc_now
    )

    project: Mapped[Project | None] = relationship(back_populates="decisions")


class CalendarEvent(Base):
    """Normalized calendar event snapshot linked to optional project and source record."""

    __tablename__ = "calendar_events"
    __table_args__ = (
        UniqueConstraint("external_id", name="external_id"),
        Index("ix_calendar_events_window", "start_at", "end_at"),
        Index("ix_calendar_events_project", "project_id"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    external_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    start_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    end_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    all_day: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    timezone_name: Mapped[str] = mapped_column(
        String(64), nullable=False, default="Asia/Kolkata"
    )
    location: Mapped[str | None] = mapped_column(String(300), nullable=True)
    html_url: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    recurrence_rule: Mapped[str | None] = mapped_column(String(500), nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="confirmed")
    project_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("projects.id", ondelete="SET NULL"),
        nullable=True,
    )
    source_record_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("source_records.id", ondelete="SET NULL"),
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now, onupdate=_utc_now
    )


class Relationship(Base):
    """Explicit typed relationship between structured entities."""

    __tablename__ = "relationships"
    __table_args__ = (
        UniqueConstraint(
            "subject_type",
            "subject_id",
            "predicate",
            "object_type",
            "object_id",
            name="triple",
        ),
        CheckConstraint(
            "predicate IN ('belongs_to_project', 'blocks', 'depends_on', "
            "'mentions_person', 'supports_decision', 'linked_to_event')",
            name="predicate_valid",
        ),
        CheckConstraint(
            "subject_type IN ('project', 'person', 'task', 'decision', "
            "'calendar_event', 'source_record')",
            name="subject_type_valid",
        ),
        CheckConstraint(
            "object_type IN ('project', 'person', 'task', 'decision', "
            "'calendar_event', 'source_record')",
            name="object_type_valid",
        ),
        Index("ix_relationships_subject", "subject_type", "subject_id"),
        Index("ix_relationships_object", "object_type", "object_id"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    subject_type: Mapped[str] = mapped_column(String(64), nullable=False)
    subject_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    predicate: Mapped[str] = mapped_column(String(64), nullable=False)
    object_type: Mapped[str] = mapped_column(String(64), nullable=False)
    object_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now
    )
