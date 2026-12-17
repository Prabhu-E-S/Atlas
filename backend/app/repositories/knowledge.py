"""Typed SQLAlchemy repository for structured knowledge entities and provenance."""

from __future__ import annotations

from datetime import UTC, date, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.database.models.evidence import EvidenceLink
from app.database.models.knowledge import (
    CalendarEvent,
    Decision,
    Person,
    Project,
    Relationship,
    SourceRecord,
    Task,
)


class KnowledgeRepository:
    """Encapsulates parameterized relational queries for ATLAS knowledge & evidence."""

    def __init__(self, session: Session) -> None:
        self._session = session

    # --- Entity Existence & Lookup ---
    def entity_exists(self, entity_type: str, entity_id: UUID) -> bool:
        model_map = {
            "project": Project,
            "person": Person,
            "task": Task,
            "decision": Decision,
            "calendar_event": CalendarEvent,
            "source_record": SourceRecord,
        }
        model = model_map.get(entity_type)
        if model is None:
            return False
        stmt = select(model.id).where(model.id == entity_id)
        return self._session.scalar(stmt) is not None

    # --- Source Records ---
    def upsert_source_record(
        self,
        *,
        source_type: str,
        external_id: str,
        uri: str | None = None,
        title: str | None = None,
        content_hash: str | None = None,
        source_updated_at: datetime | None = None,
        freshness_status: str = "current",
        metadata: dict[str, Any] | None = None,
    ) -> SourceRecord:
        now = datetime.now(UTC)
        stmt = select(SourceRecord).where(
            SourceRecord.source_type == source_type,
            SourceRecord.external_id == external_id,
        )
        existing = self._session.scalar(stmt)
        if existing is not None:
            existing.uri = uri if uri is not None else existing.uri
            existing.title = title if title is not None else existing.title
            existing.content_hash = (
                content_hash if content_hash is not None else existing.content_hash
            )
            existing.observed_at = now
            if source_updated_at is not None:
                existing.source_updated_at = source_updated_at
            existing.freshness_status = freshness_status
            if metadata is not None:
                existing.metadata_json = metadata
            self._session.flush()
            return existing

        record = SourceRecord(
            source_type=source_type,
            external_id=external_id,
            uri=uri,
            title=title,
            content_hash=content_hash,
            observed_at=now,
            source_updated_at=source_updated_at,
            freshness_status=freshness_status,
            metadata_json=metadata,
        )
        self._session.add(record)
        self._session.flush()
        return record

    def get_source_record(self, source_record_id: UUID) -> SourceRecord | None:
        return self._session.get(SourceRecord, source_record_id)

    def mark_source_freshness(
        self, source_record: SourceRecord, *, freshness_status: str
    ) -> SourceRecord:
        source_record.freshness_status = freshness_status
        self._session.flush()
        return source_record

    # --- Projects ---
    def create_project(
        self,
        *,
        name: str,
        description: str | None,
        status: str,
        start_date: date | None,
        target_date: date | None,
    ) -> Project:
        now = datetime.now(UTC)
        project = Project(
            name=name,
            description=description,
            status=status,
            start_date=start_date,
            target_date=target_date,
            created_at=now,
            updated_at=now,
        )
        self._session.add(project)
        self._session.flush()
        return project

    def get_project(self, project_id: UUID) -> Project | None:
        return self._session.get(Project, project_id)

    def list_projects(
        self, *, limit: int, offset: int
    ) -> tuple[list[tuple[Project, int, int]], int]:
        total = int(self._session.scalar(select(func.count(Project.id))) or 0)
        stmt = (
            select(Project)
            .order_by(Project.updated_at.desc(), Project.id.desc())
            .limit(limit)
            .offset(offset)
        )
        projects = list(self._session.scalars(stmt).all())
        if not projects:
            return [], total

        project_ids = [p.id for p in projects]
        count_stmt = (
            select(Task.project_id, Task.status, func.count(Task.id))
            .where(Task.project_id.in_(project_ids))
            .group_by(Task.project_id, Task.status)
        )
        totals_map: dict[UUID, int] = {pid: 0 for pid in project_ids}
        open_map: dict[UUID, int] = {pid: 0 for pid in project_ids}
        for pid, t_status, cnt in self._session.execute(count_stmt).all():
            if pid is None:
                continue
            totals_map[pid] = totals_map.get(pid, 0) + int(cnt)
            if t_status not in {"done", "cancelled"}:
                open_map[pid] = open_map.get(pid, 0) + int(cnt)

        return [(p, totals_map[p.id], open_map[p.id]) for p in projects], total

    def search_projects(self, *, query: str, limit: int) -> list[Project]:
        pattern = f"%{query.strip()}%"
        stmt = (
            select(Project)
            .where(or_(Project.name.ilike(pattern), Project.description.ilike(pattern)))
            .order_by(Project.updated_at.desc())
            .limit(limit)
        )
        return list(self._session.scalars(stmt).all())

    # --- People ---
    def create_person(
        self,
        *,
        display_name: str,
        email_hash_or_local_ref: str | None,
        notes: str | None,
    ) -> Person:
        now = datetime.now(UTC)
        person = Person(
            display_name=display_name,
            email_hash_or_local_ref=email_hash_or_local_ref,
            notes=notes,
            created_at=now,
            updated_at=now,
        )
        self._session.add(person)
        self._session.flush()
        return person

    def get_person(self, person_id: UUID) -> Person | None:
        return self._session.get(Person, person_id)

    # --- Tasks ---
    def create_task(
        self,
        *,
        title: str,
        description: str | None,
        status: str,
        priority: str,
        due_at: datetime | None,
        project_id: UUID | None,
        source_record_id: UUID | None,
    ) -> Task:
        now = datetime.now(UTC)
        task = Task(
            title=title,
            description=description,
            status=status,
            priority=priority,
            due_at=due_at,
            project_id=project_id,
            source_record_id=source_record_id,
            created_at=now,
            updated_at=now,
        )
        self._session.add(task)
        self._session.flush()
        return task

    def get_task(self, task_id: UUID) -> Task | None:
        return self._session.get(Task, task_id)

    def list_tasks(
        self,
        *,
        project_id: UUID | None = None,
        status: str | None = None,
        review_status: str | None = None,
        due_after: datetime | None = None,
        due_before: datetime | None = None,
        limit: int = 25,
        offset: int = 0,
    ) -> tuple[list[Task], int]:
        filters = []
        if project_id is not None:
            filters.append(Task.project_id == project_id)
        if status is not None:
            filters.append(Task.status == status)
        if review_status is not None:
            filters.append(Task.review_status == review_status)
        if due_after is not None:
            filters.append(Task.due_at >= due_after)
        if due_before is not None:
            filters.append(Task.due_at <= due_before)

        count_stmt = select(func.count(Task.id))
        stmt = select(Task)
        if filters:
            count_stmt = count_stmt.where(*filters)
            stmt = stmt.where(*filters)

        total = int(self._session.scalar(count_stmt) or 0)
        stmt = (
            stmt.order_by(Task.due_at.is_(None), Task.due_at.asc(), Task.updated_at.desc())
            .limit(limit)
            .offset(offset)
        )
        return list(self._session.scalars(stmt).all()), total

    def search_tasks(
        self,
        *,
        query: str,
        project_id: UUID | None = None,
        limit: int = 20,
    ) -> list[Task]:
        pattern = f"%{query.strip()}%"
        stmt = select(Task).where(
            or_(Task.title.ilike(pattern), Task.description.ilike(pattern))
        )
        if project_id is not None:
            stmt = stmt.where(Task.project_id == project_id)
        stmt = stmt.order_by(Task.updated_at.desc()).limit(limit)
        return list(self._session.scalars(stmt).all())

    # --- Decisions ---
    def create_decision(
        self,
        *,
        title: str,
        decision_text: str,
        decided_at: datetime,
        project_id: UUID | None,
        status: str = "active",
    ) -> Decision:
        now = datetime.now(UTC)
        decision = Decision(
            title=title,
            decision_text=decision_text,
            decided_at=decided_at,
            project_id=project_id,
            status=status,
            created_at=now,
            updated_at=now,
        )
        self._session.add(decision)
        self._session.flush()
        return decision

    def get_decision(self, decision_id: UUID) -> Decision | None:
        return self._session.get(Decision, decision_id)

    def list_decisions(
        self,
        *,
        project_id: UUID | None = None,
        limit: int = 20,
    ) -> list[Decision]:
        stmt = select(Decision)
        if project_id is not None:
            stmt = stmt.where(Decision.project_id == project_id)
        stmt = stmt.order_by(Decision.decided_at.desc(), Decision.id.desc()).limit(limit)
        return list(self._session.scalars(stmt).all())

    def search_decisions(
        self,
        *,
        query: str,
        project_id: UUID | None = None,
        limit: int = 15,
    ) -> list[Decision]:
        pattern = f"%{query.strip()}%"
        stmt = select(Decision).where(
            or_(Decision.title.ilike(pattern), Decision.decision_text.ilike(pattern))
        )
        if project_id is not None:
            stmt = stmt.where(Decision.project_id == project_id)
        stmt = stmt.order_by(Decision.decided_at.desc()).limit(limit)
        return list(self._session.scalars(stmt).all())

    # --- Calendar Events ---
    def create_calendar_event(
        self,
        *,
        title: str,
        start_at: datetime,
        end_at: datetime,
        all_day: bool,
        timezone_name: str,
        external_id: str | None,
        project_id: UUID | None,
        source_record_id: UUID | None,
    ) -> CalendarEvent:
        now = datetime.now(UTC)
        event = CalendarEvent(
            title=title,
            start_at=start_at,
            end_at=end_at,
            all_day=all_day,
            timezone_name=timezone_name,
            external_id=external_id,
            project_id=project_id,
            source_record_id=source_record_id,
            created_at=now,
            updated_at=now,
        )
        self._session.add(event)
        self._session.flush()
        return event

    def get_calendar_event(self, event_id: UUID) -> CalendarEvent | None:
        return self._session.get(CalendarEvent, event_id)

    def list_calendar_events(
        self,
        *,
        project_id: UUID | None = None,
        start_after: datetime | None = None,
        end_before: datetime | None = None,
        limit: int = 20,
    ) -> list[CalendarEvent]:
        stmt = select(CalendarEvent)
        if project_id is not None:
            stmt = stmt.where(CalendarEvent.project_id == project_id)
        if start_after is not None:
            stmt = stmt.where(CalendarEvent.end_at >= start_after)
        if end_before is not None:
            stmt = stmt.where(CalendarEvent.start_at <= end_before)
        stmt = stmt.order_by(CalendarEvent.start_at.asc()).limit(limit)
        return list(self._session.scalars(stmt).all())

    # --- Relationships ---
    def create_relationship(
        self,
        *,
        subject_type: str,
        subject_id: UUID,
        predicate: str,
        object_type: str,
        object_id: UUID,
        confidence: float | None = None,
    ) -> Relationship:
        existing_stmt = select(Relationship).where(
            Relationship.subject_type == subject_type,
            Relationship.subject_id == subject_id,
            Relationship.predicate == predicate,
            Relationship.object_type == object_type,
            Relationship.object_id == object_id,
        )
        existing = self._session.scalar(existing_stmt)
        if existing is not None:
            return existing

        rel = Relationship(
            subject_type=subject_type,
            subject_id=subject_id,
            predicate=predicate,
            object_type=object_type,
            object_id=object_id,
            confidence=confidence,
            created_at=datetime.now(UTC),
        )
        self._session.add(rel)
        self._session.flush()
        return rel

    def list_relationships_for_entities(
        self, *, entity_ids: list[UUID], limit: int = 50
    ) -> list[Relationship]:
        if not entity_ids:
            return []
        stmt = (
            select(Relationship)
            .where(
                or_(
                    Relationship.subject_id.in_(entity_ids),
                    Relationship.object_id.in_(entity_ids),
                )
            )
            .order_by(Relationship.created_at.desc())
            .limit(limit)
        )
        return list(self._session.scalars(stmt).all())

    # --- Evidence Links ---
    def create_evidence_link(
        self,
        *,
        record_type: str,
        record_id: UUID,
        source_record_id: UUID,
        excerpt_ref: str | None = None,
        extraction_method: str = "manual",
        confidence: float | None = None,
        is_derived: bool = False,
        conflict_flag: bool = False,
    ) -> EvidenceLink:
        link = EvidenceLink(
            record_type=record_type,
            record_id=record_id,
            source_record_id=source_record_id,
            excerpt_ref=excerpt_ref,
            extraction_method=extraction_method,
            confidence=confidence,
            is_derived=is_derived,
            conflict_flag=conflict_flag,
            created_at=datetime.now(UTC),
        )
        self._session.add(link)
        self._session.flush()
        return link

    def list_evidence_for_record(
        self, *, record_type: str, record_id: UUID, limit: int = 25
    ) -> list[tuple[EvidenceLink, SourceRecord]]:
        stmt = (
            select(EvidenceLink, SourceRecord)
            .join(SourceRecord, EvidenceLink.source_record_id == SourceRecord.id)
            .where(
                EvidenceLink.record_type == record_type,
                EvidenceLink.record_id == record_id,
            )
            .order_by(EvidenceLink.created_at.desc())
            .limit(limit)
        )
        return [(row[0], row[1]) for row in self._session.execute(stmt).all()]

    def list_evidence_for_records(
        self, *, record_pairs: list[tuple[str, UUID]], limit: int = 100
    ) -> list[tuple[EvidenceLink, SourceRecord]]:
        if not record_pairs:
            return []
        conditions = [
            (EvidenceLink.record_type == r_type) & (EvidenceLink.record_id == r_id)
            for r_type, r_id in record_pairs
        ]
        stmt = (
            select(EvidenceLink, SourceRecord)
            .join(SourceRecord, EvidenceLink.source_record_id == SourceRecord.id)
            .where(or_(*conditions))
            .order_by(EvidenceLink.created_at.desc())
            .limit(limit)
        )
        return [(row[0], row[1]) for row in self._session.execute(stmt).all()]

    def list_evidence_by_source_record(
        self, *, source_record_id: UUID, limit: int = 50
    ) -> list[tuple[EvidenceLink, SourceRecord]]:
        stmt = (
            select(EvidenceLink, SourceRecord)
            .join(SourceRecord, EvidenceLink.source_record_id == SourceRecord.id)
            .where(EvidenceLink.source_record_id == source_record_id)
            .order_by(EvidenceLink.created_at.desc())
            .limit(limit)
        )
        return [(row[0], row[1]) for row in self._session.execute(stmt).all()]
