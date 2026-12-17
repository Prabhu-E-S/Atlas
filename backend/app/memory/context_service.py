"""Deterministic structured context engine and provenance service."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy.exc import SQLAlchemyError

from app.core.errors import AtlasAPIError, DatabaseUnavailableError
from app.database.engine import DatabaseManager
from app.database.models.evidence import EvidenceLink
from app.database.models.knowledge import (
    CalendarEvent,
    Decision,
    Project,
    Relationship,
    SourceRecord,
    Task,
)
from app.repositories.knowledge import KnowledgeRepository
from app.schemas.context import (
    CalendarEventCreate,
    CalendarEventResponse,
    ConflictReportRequest,
    ContextPackage,
    ContextWarning,
    DecisionCreate,
    DecisionResponse,
    EntityReference,
    EvidenceLinkCreate,
    EvidenceReference,
    PersonCreate,
    PersonResponse,
    ProjectCreate,
    ProjectListResponse,
    ProjectResponse,
    RelationshipCreate,
    RelationshipReference,
    SourceLookupResponse,
    SourceRecordCreate,
    SourceRecordResponse,
    TaskCreate,
    TaskListResponse,
    TaskResponse,
    TaskUpdate,
)

# Controlled relationship vocabulary & allowed (subject_type, object_type) shapes.
ALLOWED_RELATIONSHIP_SHAPES: dict[str, tuple[set[str], set[str]]] = {
    "belongs_to_project": (
        {"task", "decision", "calendar_event", "source_record"},
        {"project"},
    ),
    "blocks": (
        {"task", "decision"},
        {"task", "project"},
    ),
    "depends_on": (
        {"task", "project"},
        {"task", "project"},
    ),
    "mentions_person": (
        {"task", "decision", "calendar_event", "source_record", "project"},
        {"person"},
    ),
    "supports_decision": (
        {"source_record", "task", "calendar_event"},
        {"decision"},
    ),
    "linked_to_event": (
        {"task", "project", "decision", "source_record"},
        {"calendar_event"},
    ),
}

_FORBIDDEN_METADATA_KEYS = frozenset(
    {
        "token",
        "access_token",
        "refresh_token",
        "id_token",
        "password",
        "secret",
        "api_key",
        "authorization",
        "cookie",
        "client_secret",
    }
)


def _sanitize_metadata(raw: dict[str, Any] | None) -> dict[str, Any] | None:
    if raw is None:
        return None
    sanitized: dict[str, Any] = {}
    for key, val in raw.items():
        lowered = key.lower()
        if any(bad in lowered for bad in _FORBIDDEN_METADATA_KEYS):
            raise AtlasAPIError(
                code="unsafe_source_metadata",
                message=f"Sensitive key '{key}' cannot be stored in source metadata.",
                status_code=422,
            )
        sanitized[key] = val
    return sanitized


def _validate_relationship_shape(
    *,
    subject_type: str,
    subject_id: UUID,
    predicate: str,
    object_type: str,
    object_id: UUID,
) -> None:
    allowed = ALLOWED_RELATIONSHIP_SHAPES.get(predicate)
    if allowed is None:
        raise AtlasAPIError(
            code="invalid_relationship_predicate",
            message=f"Unsupported relationship predicate '{predicate}'.",
            status_code=422,
        )
    allowed_subjects, allowed_objects = allowed
    if subject_type not in allowed_subjects or object_type not in allowed_objects:
        raise AtlasAPIError(
            code="invalid_relationship_shape",
            message=(
                f"Relationship '{subject_type} -> {predicate} -> {object_type}' "
                "is not permitted."
            ),
            status_code=422,
        )
    if subject_type == object_type and subject_id == object_id:
        raise AtlasAPIError(
            code="invalid_relationship_cycle",
            message="An entity cannot reference itself with this relationship.",
            status_code=422,
        )


def _to_source_response(src: SourceRecord) -> SourceRecordResponse:
    return SourceRecordResponse(
        id=src.id,
        source_type=src.source_type,
        external_id=src.external_id,
        uri=src.uri,
        title=src.title,
        content_hash=src.content_hash,
        observed_at=src.observed_at,
        source_updated_at=src.source_updated_at,
        freshness_status=src.freshness_status,  # type: ignore[arg-type]
        metadata=src.metadata_json,
    )


def _to_evidence_ref(link: EvidenceLink, src: SourceRecord) -> EvidenceReference:
    return EvidenceReference(
        evidence_id=link.id,
        source_record_id=src.id,
        source_type=src.source_type,
        external_id=src.external_id,
        title=src.title,
        uri=src.uri,
        observed_at=src.observed_at,
        source_updated_at=src.source_updated_at,
        freshness_status=src.freshness_status,  # type: ignore[arg-type]
        excerpt_ref=link.excerpt_ref,
        extraction_method=link.extraction_method,  # type: ignore[arg-type]
        confidence=link.confidence,
        is_derived=link.is_derived,
        conflict_flag=link.conflict_flag,
    )


def _to_relationship_ref(rel: Relationship) -> RelationshipReference:
    return RelationshipReference(
        id=rel.id,
        subject_type=rel.subject_type,  # type: ignore[arg-type]
        subject_id=rel.subject_id,
        predicate=rel.predicate,  # type: ignore[arg-type]
        object_type=rel.object_type,  # type: ignore[arg-type]
        object_id=rel.object_id,
        confidence=rel.confidence,
        created_at=rel.created_at,
    )


def _project_entity(p: Project) -> EntityReference:
    return EntityReference(
        entity_type="project",
        id=p.id,
        title=p.name,
        status=p.status,
        summary=p.description,
        review_status=p.review_status,  # type: ignore[arg-type]
        conflict_note=p.conflict_note,
        timestamp=p.updated_at,
    )


def _task_entity(t: Task) -> EntityReference:
    return EntityReference(
        entity_type="task",
        id=t.id,
        title=t.title,
        status=t.status,
        summary=t.description,
        review_status=t.review_status,  # type: ignore[arg-type]
        conflict_note=t.conflict_note,
        timestamp=t.due_at or t.updated_at,
        project_id=t.project_id,
        metadata={"priority": t.priority, "due_at": t.due_at.isoformat() if t.due_at else None},
    )


def _decision_entity(d: Decision) -> EntityReference:
    review = (
        "conflicting"
        if d.status == "conflicting"
        else "needs_review"
        if d.status == "needs_review"
        else "clear"
    )
    return EntityReference(
        entity_type="decision",
        id=d.id,
        title=d.title,
        status=d.status,
        summary=d.decision_text,
        review_status=review,  # type: ignore[arg-type]
        conflict_note=d.conflict_note,
        timestamp=d.decided_at,
        project_id=d.project_id,
        metadata={
            "superseded_by_id": str(d.superseded_by_id) if d.superseded_by_id else None
        },
    )


def _event_entity(ev: CalendarEvent) -> EntityReference:
    return EntityReference(
        entity_type="calendar_event",
        id=ev.id,
        title=ev.title,
        status="scheduled",
        timestamp=ev.start_at,
        project_id=ev.project_id,
        metadata={
            "start_at": ev.start_at.isoformat(),
            "end_at": ev.end_at.isoformat(),
            "all_day": ev.all_day,
            "timezone": ev.timezone_name,
        },
    )


def _collect_warnings(
    entities: list[EntityReference],
    evidence: list[EvidenceReference],
) -> list[ContextWarning]:
    warnings: list[ContextWarning] = []
    seen_keys: set[tuple[str, UUID]] = set()

    for ent in entities:
        if ent.review_status in {"conflicting", "needs_review"}:
            key = (ent.review_status, ent.id)
            if key not in seen_keys:
                seen_keys.add(key)
                warnings.append(
                    ContextWarning(
                        code="conflict",
                        message=ent.conflict_note
                        or f"{ent.entity_type} '{ent.title}' has conflicting evidence.",
                        record_type=ent.entity_type,
                        record_id=ent.id,
                    )
                )

    for ev in evidence:
        if ev.freshness_status == "stale":
            key = ("stale", ev.source_record_id)
            if key not in seen_keys:
                seen_keys.add(key)
                warnings.append(
                    ContextWarning(
                        code="stale_evidence",
                        message=f"Source '{ev.title or ev.external_id}' is marked stale.",
                        record_type="source_record",
                        record_id=ev.source_record_id,
                    )
                )
        elif ev.freshness_status == "unavailable":
            key = ("unavail", ev.source_record_id)
            if key not in seen_keys:
                seen_keys.add(key)
                warnings.append(
                    ContextWarning(
                        code="unavailable_evidence",
                        message=f"Source '{ev.title or ev.external_id}' is unavailable.",
                        record_type="source_record",
                        record_id=ev.source_record_id,
                    )
                )
        if ev.is_derived:
            key = ("derived", ev.evidence_id)
            if key not in seen_keys:
                seen_keys.add(key)
                warnings.append(
                    ContextWarning(
                        code="derived_fact",
                        message=(
                            f"Fact linked to '{ev.title or ev.external_id}' is model/rule derived."
                        ),
                        record_type="evidence_link",
                        record_id=ev.evidence_id,
                    )
                )
    return warnings


class ContextService:
    """Builds bounded, evidence-backed structured context from PostgreSQL."""

    def __init__(self, db_manager: DatabaseManager) -> None:
        self._db = db_manager

    def _ensure_ready(self) -> None:
        health = self._db.check_health()
        if health.status != "reachable" or not health.context_schema_ready:
            raise DatabaseUnavailableError(health.detail)

    # --- Source Records ---
    def create_or_update_source_record(
        self, payload: SourceRecordCreate
    ) -> SourceRecordResponse:
        self._ensure_ready()
        safe_meta = _sanitize_metadata(payload.metadata)
        try:
            with self._db.session_scope() as session:
                repo = KnowledgeRepository(session)
                record = repo.upsert_source_record(
                    source_type=payload.source_type,
                    external_id=payload.external_id,
                    uri=payload.uri,
                    title=payload.title,
                    content_hash=payload.content_hash,
                    source_updated_at=payload.source_updated_at,
                    freshness_status=payload.freshness_status,
                    metadata=safe_meta,
                )
                return _to_source_response(record)
        except SQLAlchemyError as exc:
            raise DatabaseUnavailableError("Failed to store source record.") from exc

    def get_evidence_lookup(
        self, source_record_id: UUID
    ) -> SourceLookupResponse:
        """Return a source record and all entities/evidence attached to it."""
        self._ensure_ready()
        try:
            with self._db.session_scope() as session:
                repo = KnowledgeRepository(session)
                src = repo.get_source_record(source_record_id)
                if src is None:
                    raise AtlasAPIError(
                        code="source_record_not_found",
                        message=f"Source record '{source_record_id}' not found.",
                        status_code=404,
                    )
                rows = repo.list_evidence_by_source_record(
                    source_record_id=source_record_id,
                    limit=50,
                )
                evidence_refs = [_to_evidence_ref(link, s) for link, s in rows]
                entities: list[EntityReference] = []
                seen_ent: set[tuple[str, UUID]] = set()
                for link, _ in rows:
                    key = (link.record_type, link.record_id)
                    if key in seen_ent:
                        continue
                    seen_ent.add(key)
                    ent = self._load_entity_ref(repo, link.record_type, link.record_id)
                    if ent is not None:
                        entities.append(ent)

                return SourceLookupResponse(
                    source_record=_to_source_response(src),
                    linked_evidence=evidence_refs,
                    linked_entities=entities,
                )
        except AtlasAPIError:
            raise
        except SQLAlchemyError as exc:
            raise DatabaseUnavailableError("Failed to query source lookup.") from exc

    def _load_entity_ref(
        self, repo: KnowledgeRepository, record_type: str, record_id: UUID
    ) -> EntityReference | None:
        if record_type == "project":
            p = repo.get_project(record_id)
            return _project_entity(p) if p else None
        if record_type == "task":
            t = repo.get_task(record_id)
            return _task_entity(t) if t else None
        if record_type == "decision":
            d = repo.get_decision(record_id)
            return _decision_entity(d) if d else None
        if record_type == "calendar_event":
            ev = repo.get_calendar_event(record_id)
            return _event_entity(ev) if ev else None
        if record_type == "person":
            person = repo.get_person(record_id)
            if person:
                return EntityReference(
                    entity_type="person",
                    id=person.id,
                    title=person.display_name,
                    status="active",
                    summary=person.notes,
                    timestamp=person.updated_at,
                )
        return None

    # --- Projects ---
    def create_project(self, payload: ProjectCreate) -> ProjectResponse:
        self._ensure_ready()
        try:
            with self._db.session_scope() as session:
                repo = KnowledgeRepository(session)
                if payload.source_record_id is not None:
                    if repo.get_source_record(payload.source_record_id) is None:
                        raise AtlasAPIError(
                            code="source_record_not_found",
                            message="Referenced source record was not found.",
                            status_code=404,
                        )
                project = repo.create_project(
                    name=payload.name.strip(),
                    description=payload.description,
                    status=payload.status,
                    start_date=payload.start_date,
                    target_date=payload.target_date,
                )
                evidence_list: list[EvidenceReference] = []
                if payload.source_record_id is not None:
                    link = repo.create_evidence_link(
                        record_type="project",
                        record_id=project.id,
                        source_record_id=payload.source_record_id,
                        excerpt_ref=payload.excerpt_ref,
                        extraction_method=payload.extraction_method,
                        is_derived=(payload.extraction_method == "model_derived"),
                    )
                    src = repo.get_source_record(payload.source_record_id)
                    if src is not None:
                        evidence_list.append(_to_evidence_ref(link, src))

                return ProjectResponse(
                    id=project.id,
                    name=project.name,
                    description=project.description,
                    status=project.status,  # type: ignore[arg-type]
                    start_date=project.start_date,
                    target_date=project.target_date,
                    review_status=project.review_status,  # type: ignore[arg-type]
                    conflict_note=project.conflict_note,
                    created_at=project.created_at,
                    updated_at=project.updated_at,
                    task_count=0,
                    open_task_count=0,
                    evidence=evidence_list,
                )
        except AtlasAPIError:
            raise
        except SQLAlchemyError as exc:
            raise DatabaseUnavailableError("Failed to create project.") from exc

    def list_projects(
        self, *, limit: int = 20, offset: int = 0
    ) -> ProjectListResponse:
        self._ensure_ready()
        try:
            with self._db.session_scope() as session:
                repo = KnowledgeRepository(session)
                rows, total = repo.list_projects(limit=limit, offset=offset)
                pairs = [("project", p.id) for p, _, _ in rows]
                ev_rows = repo.list_evidence_for_records(record_pairs=pairs)
                ev_map: dict[UUID, list[EvidenceReference]] = {}
                for link, src in ev_rows:
                    ev_map.setdefault(link.record_id, []).append(
                        _to_evidence_ref(link, src)
                    )
                items = [
                    ProjectResponse(
                        id=p.id,
                        name=p.name,
                        description=p.description,
                        status=p.status,  # type: ignore[arg-type]
                        start_date=p.start_date,
                        target_date=p.target_date,
                        review_status=p.review_status,  # type: ignore[arg-type]
                        conflict_note=p.conflict_note,
                        created_at=p.created_at,
                        updated_at=p.updated_at,
                        task_count=t_cnt,
                        open_task_count=open_cnt,
                        evidence=ev_map.get(p.id, []),
                    )
                    for p, t_cnt, open_cnt in rows
                ]
                return ProjectListResponse(
                    items=items,
                    total=total,
                    limit=limit,
                    offset=offset,
                    has_more=(offset + len(items)) < total,
                )
        except SQLAlchemyError as exc:
            raise DatabaseUnavailableError("Failed to list projects.") from exc

    # --- Tasks ---
    def create_task(self, payload: TaskCreate) -> TaskResponse:
        self._ensure_ready()
        try:
            with self._db.session_scope() as session:
                repo = KnowledgeRepository(session)
                project_name: str | None = None
                if payload.project_id is not None:
                    proj = repo.get_project(payload.project_id)
                    if proj is None:
                        raise AtlasAPIError(
                            code="project_not_found",
                            message=f"Project '{payload.project_id}' was not found.",
                            status_code=404,
                        )
                    project_name = proj.name

                source_id = payload.source_record_id
                if source_id is not None:
                    if repo.get_source_record(source_id) is None:
                        raise AtlasAPIError(
                            code="source_record_not_found",
                            message="Referenced source record was not found.",
                            status_code=404,
                        )
                elif payload.source_note and payload.source_note.strip():
                    src = repo.upsert_source_record(
                        source_type="manual",
                        external_id=f"manual-task-{datetime.now(UTC).timestamp()}",
                        title=f"Manual note for: {payload.title[:120]}",
                        metadata={"note": payload.source_note.strip()},
                    )
                    source_id = src.id

                task = repo.create_task(
                    title=payload.title.strip(),
                    description=payload.description,
                    status=payload.status,
                    priority=payload.priority,
                    due_at=payload.due_at,
                    project_id=payload.project_id,
                    source_record_id=source_id,
                )

                if payload.project_id is not None:
                    repo.create_relationship(
                        subject_type="task",
                        subject_id=task.id,
                        predicate="belongs_to_project",
                        object_type="project",
                        object_id=payload.project_id,
                    )

                evidence_list: list[EvidenceReference] = []
                if source_id is not None:
                    link = repo.create_evidence_link(
                        record_type="task",
                        record_id=task.id,
                        source_record_id=source_id,
                        excerpt_ref=payload.excerpt_ref or payload.source_note,
                        extraction_method=payload.extraction_method,
                        confidence=payload.confidence,
                        is_derived=(
                            payload.is_derived
                            or payload.extraction_method == "model_derived"
                        ),
                    )
                    src_obj = repo.get_source_record(source_id)
                    if src_obj is not None:
                        evidence_list.append(_to_evidence_ref(link, src_obj))

                return TaskResponse(
                    id=task.id,
                    title=task.title,
                    description=task.description,
                    status=task.status,  # type: ignore[arg-type]
                    priority=task.priority,  # type: ignore[arg-type]
                    due_at=task.due_at,
                    project_id=task.project_id,
                    project_name=project_name,
                    source_record_id=task.source_record_id,
                    review_status=task.review_status,  # type: ignore[arg-type]
                    conflict_note=task.conflict_note,
                    created_at=task.created_at,
                    updated_at=task.updated_at,
                    evidence=evidence_list,
                )
        except AtlasAPIError:
            raise
        except SQLAlchemyError as exc:
            raise DatabaseUnavailableError("Failed to create task.") from exc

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
    ) -> TaskListResponse:
        self._ensure_ready()
        try:
            with self._db.session_scope() as session:
                repo = KnowledgeRepository(session)
                tasks, total = repo.list_tasks(
                    project_id=project_id,
                    status=status,
                    review_status=review_status,
                    due_after=due_after,
                    due_before=due_before,
                    limit=limit,
                    offset=offset,
                )
                pairs = [("task", t.id) for t in tasks]
                ev_rows = repo.list_evidence_for_records(record_pairs=pairs)
                ev_map: dict[UUID, list[EvidenceReference]] = {}
                for link, src in ev_rows:
                    ev_map.setdefault(link.record_id, []).append(
                        _to_evidence_ref(link, src)
                    )

                proj_names: dict[UUID, str] = {}
                for t in tasks:
                    if t.project_id and t.project_id not in proj_names:
                        proj = repo.get_project(t.project_id)
                        if proj:
                            proj_names[t.project_id] = proj.name

                items = [
                    TaskResponse(
                        id=t.id,
                        title=t.title,
                        description=t.description,
                        status=t.status,  # type: ignore[arg-type]
                        priority=t.priority,  # type: ignore[arg-type]
                        due_at=t.due_at,
                        project_id=t.project_id,
                        project_name=proj_names.get(t.project_id) if t.project_id else None,
                        source_record_id=t.source_record_id,
                        review_status=t.review_status,  # type: ignore[arg-type]
                        conflict_note=t.conflict_note,
                        created_at=t.created_at,
                        updated_at=t.updated_at,
                        evidence=ev_map.get(t.id, []),
                    )
                    for t in tasks
                ]
                return TaskListResponse(
                    items=items,
                    total=total,
                    limit=limit,
                    offset=offset,
                    has_more=(offset + len(items)) < total,
                )
        except SQLAlchemyError as exc:
            raise DatabaseUnavailableError("Failed to list tasks.") from exc

    def update_task(self, task_id: UUID, payload: TaskUpdate) -> TaskResponse:
        self._ensure_ready()
        try:
            with self._db.session_scope() as session:
                repo = KnowledgeRepository(session)
                task = repo.get_task(task_id)
                if task is None:
                    raise AtlasAPIError(
                        code="task_not_found",
                        message=f"Task '{task_id}' was not found.",
                        status_code=404,
                    )

                if payload.title is not None:
                    task.title = payload.title.strip()
                if payload.description is not None:
                    task.description = payload.description
                if payload.status is not None:
                    task.status = payload.status
                if payload.priority is not None:
                    task.priority = payload.priority
                if payload.due_at is not None:
                    task.due_at = payload.due_at
                if payload.project_id is not None:
                    proj = repo.get_project(payload.project_id)
                    if proj is None:
                        raise AtlasAPIError(
                            code="project_not_found",
                            message=f"Project '{payload.project_id}' was not found.",
                            status_code=404,
                        )
                    task.project_id = payload.project_id
                    repo.create_relationship(
                        subject_type="task",
                        subject_id=task.id,
                        predicate="belongs_to_project",
                        object_type="project",
                        object_id=payload.project_id,
                    )

                task.updated_at = datetime.now(UTC)
                session.flush()

                proj_name = None
                if task.project_id:
                    p = repo.get_project(task.project_id)
                    proj_name = p.name if p else None

                ev_rows = repo.list_evidence_for_record(record_type="task", record_id=task.id)
                return TaskResponse(
                    id=task.id,
                    title=task.title,
                    description=task.description,
                    status=task.status,  # type: ignore[arg-type]
                    priority=task.priority,  # type: ignore[arg-type]
                    due_at=task.due_at,
                    project_id=task.project_id,
                    project_name=proj_name,
                    source_record_id=task.source_record_id,
                    review_status=task.review_status,  # type: ignore[arg-type]
                    conflict_note=task.conflict_note,
                    created_at=task.created_at,
                    updated_at=task.updated_at,
                    evidence=[_to_evidence_ref(link, src) for link, src in ev_rows],
                )
        except AtlasAPIError:
            raise
        except SQLAlchemyError as exc:
            raise DatabaseUnavailableError("Failed to update task.") from exc

    # --- Decisions (Historical Preservation) ---
    def create_decision(self, payload: DecisionCreate) -> DecisionResponse:
        self._ensure_ready()
        try:
            with self._db.session_scope() as session:
                repo = KnowledgeRepository(session)
                if payload.project_id is not None:
                    if repo.get_project(payload.project_id) is None:
                        raise AtlasAPIError(
                            code="project_not_found",
                            message=f"Project '{payload.project_id}' was not found.",
                            status_code=404,
                        )
                if payload.source_record_id is not None:
                    if repo.get_source_record(payload.source_record_id) is None:
                        raise AtlasAPIError(
                            code="source_record_not_found",
                            message="Referenced source record was not found.",
                            status_code=404,
                        )

                decision = repo.create_decision(
                    title=payload.title.strip(),
                    decision_text=payload.decision_text.strip(),
                    decided_at=payload.decided_at or datetime.now(UTC),
                    project_id=payload.project_id,
                    status="active",
                )
                if payload.project_id is not None:
                    repo.create_relationship(
                        subject_type="decision",
                        subject_id=decision.id,
                        predicate="belongs_to_project",
                        object_type="project",
                        object_id=payload.project_id,
                    )

                evidence_list: list[EvidenceReference] = []
                if payload.source_record_id is not None:
                    link = repo.create_evidence_link(
                        record_type="decision",
                        record_id=decision.id,
                        source_record_id=payload.source_record_id,
                        excerpt_ref=payload.excerpt_ref,
                        extraction_method=payload.extraction_method,
                        is_derived=(
                            payload.is_derived
                            or payload.extraction_method == "model_derived"
                        ),
                    )
                    src = repo.get_source_record(payload.source_record_id)
                    if src is not None:
                        evidence_list.append(_to_evidence_ref(link, src))

                return DecisionResponse(
                    id=decision.id,
                    title=decision.title,
                    decision_text=decision.decision_text,
                    decided_at=decision.decided_at,
                    project_id=decision.project_id,
                    status=decision.status,  # type: ignore[arg-type]
                    superseded_by_id=decision.superseded_by_id,
                    conflict_note=decision.conflict_note,
                    created_at=decision.created_at,
                    updated_at=decision.updated_at,
                    evidence=evidence_list,
                )
        except AtlasAPIError:
            raise
        except SQLAlchemyError as exc:
            raise DatabaseUnavailableError("Failed to create decision.") from exc

    def supersede_decision(
        self, old_decision_id: UUID, payload: DecisionCreate
    ) -> DecisionResponse:
        """Preserve historical decision as 'superseded' and create a new active record."""
        self._ensure_ready()
        try:
            with self._db.session_scope() as session:
                repo = KnowledgeRepository(session)
                old = repo.get_decision(old_decision_id)
                if old is None:
                    raise AtlasAPIError(
                        code="decision_not_found",
                        message=f"Decision '{old_decision_id}' was not found.",
                        status_code=404,
                    )
                target_project = payload.project_id or old.project_id
                if target_project is not None and repo.get_project(target_project) is None:
                    raise AtlasAPIError(
                        code="project_not_found",
                        message=f"Project '{target_project}' was not found.",
                        status_code=404,
                    )

                new_dec = repo.create_decision(
                    title=payload.title.strip(),
                    decision_text=payload.decision_text.strip(),
                    decided_at=payload.decided_at or datetime.now(UTC),
                    project_id=target_project,
                    status="active",
                )
                old.status = "superseded"
                old.superseded_by_id = new_dec.id
                old.updated_at = datetime.now(UTC)
                session.flush()

                if target_project is not None:
                    repo.create_relationship(
                        subject_type="decision",
                        subject_id=new_dec.id,
                        predicate="belongs_to_project",
                        object_type="project",
                        object_id=target_project,
                    )

                evidence_list: list[EvidenceReference] = []
                if payload.source_record_id is not None:
                    if repo.get_source_record(payload.source_record_id) is None:
                        raise AtlasAPIError(
                            code="source_record_not_found",
                            message="Referenced source record was not found.",
                            status_code=404,
                        )
                    link = repo.create_evidence_link(
                        record_type="decision",
                        record_id=new_dec.id,
                        source_record_id=payload.source_record_id,
                        excerpt_ref=payload.excerpt_ref,
                        extraction_method=payload.extraction_method,
                        is_derived=(
                            payload.is_derived
                            or payload.extraction_method == "model_derived"
                        ),
                    )
                    src = repo.get_source_record(payload.source_record_id)
                    if src is not None:
                        evidence_list.append(_to_evidence_ref(link, src))

                return DecisionResponse(
                    id=new_dec.id,
                    title=new_dec.title,
                    decision_text=new_dec.decision_text,
                    decided_at=new_dec.decided_at,
                    project_id=new_dec.project_id,
                    status=new_dec.status,  # type: ignore[arg-type]
                    superseded_by_id=new_dec.superseded_by_id,
                    conflict_note=new_dec.conflict_note,
                    created_at=new_dec.created_at,
                    updated_at=new_dec.updated_at,
                    evidence=evidence_list,
                )
        except AtlasAPIError:
            raise
        except SQLAlchemyError as exc:
            raise DatabaseUnavailableError("Failed to supersede decision.") from exc

    # --- People & Calendar Events ---
    def create_person(self, payload: PersonCreate) -> PersonResponse:
        self._ensure_ready()
        try:
            with self._db.session_scope() as session:
                repo = KnowledgeRepository(session)
                person = repo.create_person(
                    display_name=payload.display_name.strip(),
                    email_hash_or_local_ref=payload.email_hash_or_local_ref,
                    notes=payload.notes,
                )
                return PersonResponse(
                    id=person.id,
                    display_name=person.display_name,
                    email_hash_or_local_ref=person.email_hash_or_local_ref,
                    notes=person.notes,
                    created_at=person.created_at,
                    updated_at=person.updated_at,
                )
        except SQLAlchemyError as exc:
            raise DatabaseUnavailableError("Failed to create person.") from exc

    def create_calendar_event(
        self, payload: CalendarEventCreate
    ) -> CalendarEventResponse:
        self._ensure_ready()
        if payload.end_at < payload.start_at:
            raise AtlasAPIError(
                code="invalid_event_window",
                message="Event end_at must not precede start_at.",
                status_code=422,
            )
        try:
            with self._db.session_scope() as session:
                repo = KnowledgeRepository(session)
                if payload.project_id is not None and repo.get_project(payload.project_id) is None:
                    raise AtlasAPIError(
                        code="project_not_found",
                        message=f"Project '{payload.project_id}' was not found.",
                        status_code=404,
                    )
                if (
                    payload.source_record_id is not None
                    and repo.get_source_record(payload.source_record_id) is None
                ):
                    raise AtlasAPIError(
                        code="source_record_not_found",
                        message="Referenced source record was not found.",
                        status_code=404,
                    )

                event = repo.create_calendar_event(
                    title=payload.title.strip(),
                    start_at=payload.start_at,
                    end_at=payload.end_at,
                    all_day=payload.all_day,
                    timezone_name=payload.timezone_name,
                    external_id=payload.external_id,
                    project_id=payload.project_id,
                    source_record_id=payload.source_record_id,
                )
                if payload.project_id is not None:
                    repo.create_relationship(
                        subject_type="calendar_event",
                        subject_id=event.id,
                        predicate="belongs_to_project",
                        object_type="project",
                        object_id=payload.project_id,
                    )
                if payload.source_record_id is not None:
                    repo.create_evidence_link(
                        record_type="calendar_event",
                        record_id=event.id,
                        source_record_id=payload.source_record_id,
                        extraction_method="manual",
                    )

                return CalendarEventResponse(
                    id=event.id,
                    external_id=event.external_id,
                    title=event.title,
                    start_at=event.start_at,
                    end_at=event.end_at,
                    all_day=event.all_day,
                    timezone_name=event.timezone_name,
                    project_id=event.project_id,
                    source_record_id=event.source_record_id,
                    created_at=event.created_at,
                    updated_at=event.updated_at,
                )
        except AtlasAPIError:
            raise
        except SQLAlchemyError as exc:
            raise DatabaseUnavailableError("Failed to create calendar event.") from exc

    # --- Relationships & Evidence ---
    def create_relationship(self, payload: RelationshipCreate) -> RelationshipReference:
        self._ensure_ready()
        _validate_relationship_shape(
            subject_type=payload.subject_type,
            subject_id=payload.subject_id,
            predicate=payload.predicate,
            object_type=payload.object_type,
            object_id=payload.object_id,
        )
        try:
            with self._db.session_scope() as session:
                repo = KnowledgeRepository(session)
                if not repo.entity_exists(payload.subject_type, payload.subject_id):
                    raise AtlasAPIError(
                        code="subject_entity_not_found",
                        message=f"Subject {payload.subject_type} '{payload.subject_id}' not found.",
                        status_code=404,
                    )
                if not repo.entity_exists(payload.object_type, payload.object_id):
                    raise AtlasAPIError(
                        code="object_entity_not_found",
                        message=f"Object {payload.object_type} '{payload.object_id}' not found.",
                        status_code=404,
                    )
                rel = repo.create_relationship(
                    subject_type=payload.subject_type,
                    subject_id=payload.subject_id,
                    predicate=payload.predicate,
                    object_type=payload.object_type,
                    object_id=payload.object_id,
                    confidence=payload.confidence,
                )
                return _to_relationship_ref(rel)
        except AtlasAPIError:
            raise
        except SQLAlchemyError as exc:
            raise DatabaseUnavailableError("Failed to create relationship.") from exc

    def attach_evidence(self, payload: EvidenceLinkCreate) -> EvidenceReference:
        self._ensure_ready()
        try:
            with self._db.session_scope() as session:
                repo = KnowledgeRepository(session)
                if payload.record_type != "claim" and not repo.entity_exists(
                    payload.record_type, payload.record_id
                ):
                    raise AtlasAPIError(
                        code="record_not_found",
                        message=f"{payload.record_type} '{payload.record_id}' was not found.",
                        status_code=404,
                    )
                src = repo.get_source_record(payload.source_record_id)
                if src is None:
                    raise AtlasAPIError(
                        code="source_record_not_found",
                        message="Referenced source record was not found.",
                        status_code=404,
                    )
                link = repo.create_evidence_link(
                    record_type=payload.record_type,
                    record_id=payload.record_id,
                    source_record_id=payload.source_record_id,
                    excerpt_ref=payload.excerpt_ref,
                    extraction_method=payload.extraction_method,
                    confidence=payload.confidence,
                    is_derived=(
                        payload.is_derived
                        or payload.extraction_method == "model_derived"
                    ),
                    conflict_flag=payload.conflict_flag,
                )
                return _to_evidence_ref(link, src)
        except AtlasAPIError:
            raise
        except SQLAlchemyError as exc:
            raise DatabaseUnavailableError("Failed to attach evidence link.") from exc

    def get_related_source_records(
        self, *, record_type: str, record_id: UUID, limit: int = 25
    ) -> list[EvidenceReference]:
        """Return bounded provenance evidence attached to a record."""
        self._ensure_ready()
        try:
            with self._db.session_scope() as session:
                repo = KnowledgeRepository(session)
                rows = repo.list_evidence_for_record(
                    record_type=record_type,
                    record_id=record_id,
                    limit=limit,
                )
                return [_to_evidence_ref(link, src) for link, src in rows]
        except SQLAlchemyError as exc:
            raise DatabaseUnavailableError("Failed to query evidence links.") from exc

    def report_conflict(self, payload: ConflictReportRequest) -> EntityReference:
        """Preserve contradictory evidence and flag the affected fact for review."""
        self._ensure_ready()
        try:
            with self._db.session_scope() as session:
                repo = KnowledgeRepository(session)
                src = repo.get_source_record(payload.conflicting_source_record_id)
                if src is None:
                    raise AtlasAPIError(
                        code="source_record_not_found",
                        message="Conflicting source record was not found.",
                        status_code=404,
                    )

                repo.create_evidence_link(
                    record_type=payload.record_type,
                    record_id=payload.record_id,
                    source_record_id=src.id,
                    excerpt_ref=payload.excerpt_ref,
                    extraction_method=payload.extraction_method,
                    conflict_flag=True,
                )

                now = datetime.now(UTC)
                if payload.record_type == "task":
                    task = repo.get_task(payload.record_id)
                    if task is None:
                        raise AtlasAPIError(
                            code="task_not_found",
                            message="Target task not found.",
                            status_code=404,
                        )
                    task.review_status = "conflicting"
                    task.conflict_note = payload.conflict_note
                    task.updated_at = now
                    session.flush()
                    return _task_entity(task)

                if payload.record_type == "project":
                    proj = repo.get_project(payload.record_id)
                    if proj is None:
                        raise AtlasAPIError(
                            code="project_not_found",
                            message="Target project not found.",
                            status_code=404,
                        )
                    proj.review_status = "conflicting"
                    proj.conflict_note = payload.conflict_note
                    proj.updated_at = now
                    session.flush()
                    return _project_entity(proj)

                decision = repo.get_decision(payload.record_id)
                if decision is None:
                    raise AtlasAPIError(
                        code="decision_not_found",
                        message="Target decision not found.",
                        status_code=404,
                    )
                decision.status = "conflicting"
                decision.conflict_note = payload.conflict_note
                decision.updated_at = now
                session.flush()
                return _decision_entity(decision)
        except AtlasAPIError:
            raise
        except SQLAlchemyError as exc:
            raise DatabaseUnavailableError("Failed to record conflict.") from exc

    # --- Deterministic Context Assembly ---
    def get_project_context(
        self, project_id: UUID, *, max_items: int = 20
    ) -> ContextPackage:
        """Assemble bounded structured context and provenance for one project."""
        self._ensure_ready()
        bounded = min(max(1, max_items), 25)
        try:
            with self._db.session_scope() as session:
                repo = KnowledgeRepository(session)
                project = repo.get_project(project_id)
                if project is None:
                    raise AtlasAPIError(
                        code="project_not_found",
                        message=f"Project '{project_id}' was not found.",
                        status_code=404,
                    )
                tasks, _ = repo.list_tasks(project_id=project_id, limit=bounded, offset=0)
                decisions = repo.list_decisions(project_id=project_id, limit=bounded)
                events = repo.list_calendar_events(project_id=project_id, limit=bounded)

                entities: list[EntityReference] = [_project_entity(project)]
                record_pairs: list[tuple[str, UUID]] = [("project", project.id)]

                for t in tasks:
                    entities.append(_task_entity(t))
                    record_pairs.append(("task", t.id))
                for d in decisions:
                    entities.append(_decision_entity(d))
                    record_pairs.append(("decision", d.id))
                for ev in events:
                    entities.append(_event_entity(ev))
                    record_pairs.append(("calendar_event", ev.id))

                entity_ids = [ent.id for ent in entities]
                rels = repo.list_relationships_for_entities(entity_ids=entity_ids, limit=50)
                ev_rows = repo.list_evidence_for_records(record_pairs=record_pairs, limit=50)

                evidence_refs = [_to_evidence_ref(link, src) for link, src in ev_rows]
                rel_refs = [_to_relationship_ref(r) for r in rels]
                warnings = _collect_warnings(entities, evidence_refs)

                return ContextPackage(
                    query=f"project:{project.name}",
                    entities=entities[:25],
                    relationships=rel_refs[:50],
                    evidence=evidence_refs[:50],
                    warnings=warnings,
                    generated_at=datetime.now(UTC),
                )
        except AtlasAPIError:
            raise
        except SQLAlchemyError as exc:
            raise DatabaseUnavailableError("Failed to assemble project context.") from exc

    def get_tasks_due_in_period(
        self,
        *,
        start_at: datetime,
        end_at: datetime,
        project_id: UUID | None = None,
        limit: int = 25,
    ) -> ContextPackage:
        """Assemble bounded context package for tasks due inside a time window."""
        self._ensure_ready()
        bounded = min(max(1, limit), 25)
        try:
            with self._db.session_scope() as session:
                repo = KnowledgeRepository(session)
                tasks, _ = repo.list_tasks(
                    project_id=project_id,
                    due_after=start_at,
                    due_before=end_at,
                    limit=bounded,
                    offset=0,
                )
                entities = [_task_entity(t) for t in tasks]
                pairs = [("task", t.id) for t in tasks]
                ev_rows = repo.list_evidence_for_records(record_pairs=pairs, limit=50)
                rels = repo.list_relationships_for_entities(
                    entity_ids=[t.id for t in tasks], limit=50
                )
                evidence_refs = [_to_evidence_ref(link, src) for link, src in ev_rows]
                warnings = _collect_warnings(entities, evidence_refs)
                return ContextPackage(
                    query=f"tasks_due:{start_at.isoformat()}..{end_at.isoformat()}",
                    entities=entities,
                    relationships=[_to_relationship_ref(r) for r in rels],
                    evidence=evidence_refs,
                    warnings=warnings,
                    generated_at=datetime.now(UTC),
                )
        except SQLAlchemyError as exc:
            raise DatabaseUnavailableError("Failed to query tasks due in period.") from exc

    def get_timeline(
        self,
        *,
        start_at: datetime | None = None,
        end_at: datetime | None = None,
        project_id: UUID | None = None,
        limit: int = 25,
    ) -> ContextPackage:
        """Assemble chronological timeline across tasks, decisions, and events."""
        self._ensure_ready()
        bounded = min(max(1, limit), 25)
        try:
            with self._db.session_scope() as session:
                repo = KnowledgeRepository(session)
                tasks, _ = repo.list_tasks(
                    project_id=project_id,
                    due_after=start_at,
                    due_before=end_at,
                    limit=bounded,
                    offset=0,
                )
                events = repo.list_calendar_events(
                    project_id=project_id,
                    start_after=start_at,
                    end_before=end_at,
                    limit=bounded,
                )
                decisions = repo.list_decisions(project_id=project_id, limit=bounded)

                entities: list[EntityReference] = (
                    [_task_entity(t) for t in tasks]
                    + [_event_entity(ev) for ev in events]
                    + [_decision_entity(d) for d in decisions]
                )
                entities.sort(
                    key=lambda item: item.timestamp or datetime.min.replace(tzinfo=UTC)
                )
                entities = entities[:bounded]

                pairs = [(ent.entity_type, ent.id) for ent in entities]
                ev_rows = repo.list_evidence_for_records(record_pairs=pairs, limit=50)
                rels = repo.list_relationships_for_entities(
                    entity_ids=[ent.id for ent in entities], limit=50
                )
                evidence_refs = [_to_evidence_ref(link, src) for link, src in ev_rows]
                warnings = _collect_warnings(entities, evidence_refs)

                return ContextPackage(
                    query="timeline",
                    entities=entities,
                    relationships=[_to_relationship_ref(r) for r in rels],
                    evidence=evidence_refs,
                    warnings=warnings,
                    generated_at=datetime.now(UTC),
                )
        except SQLAlchemyError as exc:
            raise DatabaseUnavailableError("Failed to assemble timeline context.") from exc

    def build_context_for_query(
        self,
        *,
        query: str,
        project_id: UUID | None = None,
        limit: int = 20,
    ) -> ContextPackage:
        """Deterministically query structured entities matching search terms + provenance."""
        self._ensure_ready()
        bounded = min(max(1, limit), 25)
        try:
            with self._db.session_scope() as session:
                repo = KnowledgeRepository(session)
                projects = (
                    [repo.get_project(project_id)]
                    if project_id is not None
                    else repo.search_projects(query=query, limit=bounded)
                )
                projects_clean = [p for p in projects if p is not None]
                tasks = repo.search_tasks(query=query, project_id=project_id, limit=bounded)
                decisions = repo.search_decisions(
                    query=query, project_id=project_id, limit=bounded
                )

                entities: list[EntityReference] = (
                    [_project_entity(p) for p in projects_clean]
                    + [_task_entity(t) for t in tasks]
                    + [_decision_entity(d) for d in decisions]
                )[:bounded]

                pairs = [(ent.entity_type, ent.id) for ent in entities]
                ev_rows = repo.list_evidence_for_records(record_pairs=pairs, limit=50)
                rels = repo.list_relationships_for_entities(
                    entity_ids=[ent.id for ent in entities], limit=50
                )
                evidence_refs = [_to_evidence_ref(link, src) for link, src in ev_rows]
                warnings = _collect_warnings(entities, evidence_refs)

                return ContextPackage(
                    query=query,
                    entities=entities,
                    relationships=[_to_relationship_ref(r) for r in rels],
                    evidence=evidence_refs,
                    warnings=warnings,
                    generated_at=datetime.now(UTC),
                )
        except SQLAlchemyError as exc:
            raise DatabaseUnavailableError("Failed to query context engine.") from exc
