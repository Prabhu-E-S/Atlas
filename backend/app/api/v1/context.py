"""Structured context, provenance, decision, conflict, and relationship endpoints."""

from datetime import datetime
from uuid import UUID

from fastapi import APIRouter, Depends, Query, status

from app.api.deps import get_context_service
from app.memory.context_service import ContextService
from app.schemas.context import (
    CalendarEventCreate,
    CalendarEventResponse,
    ConflictReportRequest,
    ContextPackage,
    DecisionCreate,
    DecisionResponse,
    EntityReference,
    EvidenceLinkCreate,
    EvidenceReference,
    PersonCreate,
    PersonResponse,
    RecordType,
    RelationshipCreate,
    RelationshipReference,
    SourceLookupResponse,
    SourceRecordCreate,
    SourceRecordResponse,
)

router = APIRouter(prefix="/context", tags=["context"])


@router.post("/sources", response_model=SourceRecordResponse, status_code=status.HTTP_201_CREATED)
def upsert_source_record(
    payload: SourceRecordCreate,
    context_service: ContextService = Depends(get_context_service),  # noqa: B008
) -> SourceRecordResponse:
    """Create or update a normalized SourceRecord evidence envelope."""
    return context_service.create_or_update_source_record(payload)


@router.get("/sources/{source_record_id}", response_model=SourceLookupResponse)
def lookup_source_record(
    source_record_id: UUID,
    context_service: ContextService = Depends(get_context_service),  # noqa: B008
) -> SourceLookupResponse:
    """Inspect a source record and every domain record linked to it."""
    return context_service.get_evidence_lookup(source_record_id)


@router.post("/decisions", response_model=DecisionResponse, status_code=status.HTTP_201_CREATED)
def create_decision(
    payload: DecisionCreate,
    context_service: ContextService = Depends(get_context_service),  # noqa: B008
) -> DecisionResponse:
    """Record a project/workspace decision with optional source evidence."""
    return context_service.create_decision(payload)


@router.post(
    "/decisions/{decision_id}/supersede",
    response_model=DecisionResponse,
    status_code=status.HTTP_201_CREATED,
)
def supersede_decision(
    decision_id: UUID,
    payload: DecisionCreate,
    context_service: ContextService = Depends(get_context_service),  # noqa: B008
) -> DecisionResponse:
    """Create a replacement decision while preserving the prior one as superseded."""
    return context_service.supersede_decision(decision_id, payload)


@router.post("/people", response_model=PersonResponse, status_code=status.HTTP_201_CREATED)
def create_person(
    payload: PersonCreate,
    context_service: ContextService = Depends(get_context_service),  # noqa: B008
) -> PersonResponse:
    """Create a person reference with minimized personal data."""
    return context_service.create_person(payload)


@router.post("/events", response_model=CalendarEventResponse, status_code=status.HTTP_201_CREATED)
def create_event(
    payload: CalendarEventCreate,
    context_service: ContextService = Depends(get_context_service),  # noqa: B008
) -> CalendarEventResponse:
    """Create a normalized calendar event record."""
    return context_service.create_calendar_event(payload)


@router.post(
    "/relationships",
    response_model=RelationshipReference,
    status_code=status.HTTP_201_CREATED,
)
def create_relationship(
    payload: RelationshipCreate,
    context_service: ContextService = Depends(get_context_service),  # noqa: B008
) -> RelationshipReference:
    """Create a controlled relationship edge between existing domain records."""
    return context_service.create_relationship(payload)


@router.post("/evidence", response_model=EvidenceReference, status_code=status.HTTP_201_CREATED)
def attach_evidence(
    payload: EvidenceLinkCreate,
    context_service: ContextService = Depends(get_context_service),  # noqa: B008
) -> EvidenceReference:
    """Attach source provenance to an existing entity or claim."""
    return context_service.attach_evidence(payload)


@router.get("/evidence/{record_type}/{record_id}", response_model=list[EvidenceReference])
def list_evidence_for_record(
    record_type: RecordType,
    record_id: UUID,
    limit: int = Query(default=25, ge=1, le=50),
    context_service: ContextService = Depends(get_context_service),  # noqa: B008
) -> list[EvidenceReference]:
    """Retrieve all source evidence links supporting a record."""
    return context_service.get_related_source_records(
        record_type=record_type,
        record_id=record_id,
        limit=limit,
    )


@router.post("/conflicts", response_model=EntityReference)
def report_conflict(
    payload: ConflictReportRequest,
    context_service: ContextService = Depends(get_context_service),  # noqa: B008
) -> EntityReference:
    """Retain contradictory source evidence and mark the record as conflicting."""
    return context_service.report_conflict(payload)


@router.get("/query", response_model=ContextPackage)
def query_context(
    q: str = Query(min_length=1, max_length=200),
    project_id: UUID | None = None,
    limit: int = Query(default=20, ge=1, le=25),
    context_service: ContextService = Depends(get_context_service),  # noqa: B008
) -> ContextPackage:
    """Return bounded structured context and provenance matching a deterministic query."""
    return context_service.build_context_for_query(
        query=q,
        project_id=project_id,
        limit=limit,
    )


@router.get("/timeline", response_model=ContextPackage)
def get_timeline(
    start_at: datetime | None = None,
    end_at: datetime | None = None,
    project_id: UUID | None = None,
    limit: int = Query(default=25, ge=1, le=25),
    context_service: ContextService = Depends(get_context_service),  # noqa: B008
) -> ContextPackage:
    """Return chronological tasks, decisions, and events with provenance."""
    return context_service.get_timeline(
        start_at=start_at,
        end_at=end_at,
        project_id=project_id,
        limit=limit,
    )
