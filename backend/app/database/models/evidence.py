"""SQLAlchemy ORM model for claim/entity provenance links to source records."""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    String,
    Text,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base
from app.database.models.knowledge import SourceRecord


def _utc_now() -> datetime:
    return datetime.now(UTC)


class EvidenceLink(Base):
    """Durable link tracing an ATLAS fact, task, or decision back to a SourceRecord."""

    __tablename__ = "evidence_links"
    __table_args__ = (
        CheckConstraint(
            "record_type IN ('project', 'person', 'task', 'decision', 'calendar_event', 'claim')",
            name="record_type_valid",
        ),
        CheckConstraint(
            "extraction_method IN ('manual', 'provider_sync', 'rule_extracted', 'model_derived')",
            name="extraction_method_valid",
        ),
        Index("ix_evidence_links_record", "record_type", "record_id"),
        Index("ix_evidence_links_source", "source_record_id"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    record_type: Mapped[str] = mapped_column(String(64), nullable=False)
    record_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    source_record_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("source_records.id", ondelete="CASCADE"),
        nullable=False,
    )
    excerpt_ref: Mapped[str | None] = mapped_column(Text, nullable=True)
    extraction_method: Mapped[str] = mapped_column(
        String(64), nullable=False, default="manual"
    )
    confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    is_derived: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    conflict_flag: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now
    )

    source_record: Mapped[SourceRecord] = relationship()
