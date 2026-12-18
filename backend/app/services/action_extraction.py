"""Evidence-linked action extraction, project suggestion, and explicit linking service."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING
from uuid import UUID

from fastapi import status
from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.errors import AtlasAPIError, DatabaseUnavailableError
from app.database.engine import DatabaseManager
from app.database.models.integrations import ExternalObjectMap, ProposedTask
from app.database.models.knowledge import CalendarEvent, Project, SourceRecord
from app.database.models.runtime import AuditEvent
from app.integrations.calendar.normalizers import as_utc
from app.repositories.knowledge import KnowledgeRepository

if TYPE_CHECKING:
    from app.integrations.gmail.normalizers import NormalizedGmailMessage
from app.schemas.google import (
    ConfirmProposedTaskRequest,
    GoogleCalendarEventRecord,
    GoogleEmailMessageRecord,
    ProposedTaskListResponse,
    ProposedTaskRecord,
)

_ACTION_PATTERNS: tuple[tuple[re.Pattern[str], float, str], ...] = (
    (
        re.compile(
            r"\b(?:action required|action item|todo)\s*[:\-]?\s*([^.!?\n]{8,140})",
            re.I,
        ),
        0.9,
        "Explicit action-item phrasing",
    ),
    (
        re.compile(
            r"\bplease\s+(review|send|confirm|complete|update|approve|submit|share|prepare|sign|fix|check)\b([^.!?\n]{0,120})",
            re.I,
        ),
        0.85,
        "Direct request phrasing",
    ),
    (
        re.compile(
            r"\b(?:can you|could you|kindly|need you to)\s+([a-z]+[^.!?\n]{6,120})",
            re.I,
        ),
        0.78,
        "Polite request phrasing",
    ),
    (
        re.compile(
            r"\b(?:deadline|due(?:\s+by|\s+on)?|submit\s+by|before\s+eod)\b([^.!?\n]{0,110})",
            re.I,
        ),
        0.82,
        "Deadline or due-date mention",
    ),
    (
        re.compile(r"\bfollow[\s-]+up\s+(?:on|with)?([^.!?\n]{5,110})", re.I),
        0.72,
        "Follow-up cue",
    ),
)

_URGENT_WORDS_RE = re.compile(r"\b(?:urgent|asap|immediately|critical|blocker)\b", re.I)
_HIGH_WORDS_RE = re.compile(
    r"\b(?:deadline|due|eod|end of day|today|tomorrow|approve|sign off)\b",
    re.I,
)
_ISO_DATE_RE = re.compile(r"\b(20\d{2}-\d{2}-\d{2})\b")
_WEEKDAY_MAP = {
    "monday": 0,
    "tuesday": 1,
    "wednesday": 2,
    "thursday": 3,
    "friday": 4,
    "saturday": 5,
    "sunday": 6,
}
_STOP_WORDS = frozenset(
    {
        "about",
        "atlas",
        "build",
        "check",
        "client",
        "daily",
        "email",
        "files",
        "from",
        "have",
        "local",
        "meeting",
        "notes",
        "phase",
        "please",
        "project",
        "review",
        "status",
        "tasks",
        "team",
        "that",
        "this",
        "update",
        "week",
        "with",
        "work",
        "workspace",
    }
)


@dataclass(frozen=True, slots=True)
class ProjectSuggestion:
    """Explainable read-only project match suggestion."""

    project_id: UUID | None
    project_name: str | None
    match_reason: str | None
    confidence: float


@dataclass(frozen=True, slots=True)
class ExtractedTaskCandidate:
    """Deterministic action-item candidate bound to an exact email evidence excerpt."""

    proposed_title: str
    proposed_description: str | None
    suggested_due_at: datetime | None
    suggested_priority: str
    confidence: float
    evidence_excerpt: str


def suggest_project_match(
    text: str,
    projects: list[Project],
) -> ProjectSuggestion:
    """Match normalized text against existing ATLAS Projects with explainable reasons."""
    haystack = text.lower()
    if not haystack.strip() or not projects:
        return ProjectSuggestion(None, None, None, 0.0)

    best: tuple[float, Project, str] | None = None
    for proj in projects:
        name_clean = proj.name.strip()
        name_lower = name_clean.lower()
        slug_clean = re.sub(r"[^a-z0-9]+", "-", name_lower).strip("-")

        if len(name_lower) >= 3 and re.search(rf"\b{re.escape(name_lower)}\b", haystack):
            score = 0.92
            reason = f"Matched project name '{name_clean}' in message/event text."
        elif len(slug_clean) >= 3 and re.search(rf"\b{re.escape(slug_clean)}\b", haystack):
            score = 0.85
            reason = f"Matched project slug '{slug_clean}' in message/event text."
        else:
            desc = (proj.description or "").lower()
            tokens = {
                tok
                for tok in re.findall(r"[a-z0-9]{4,}", f"{name_lower} {desc}")
                if tok not in _STOP_WORDS
            }
            hits = sorted(tok for tok in tokens if re.search(rf"\b{re.escape(tok)}\b", haystack))
            single_strong = len(hits) == 1 and hits[0] in name_lower and len(hits[0]) >= 5
            if len(hits) < 2 and not single_strong:
                continue
            score = min(0.76, 0.55 + 0.08 * len(hits))
            reason = f"Matched keyword(s) {', '.join(hits[:3])} from project '{name_clean}'."

        if best is None or score > best[0]:
            best = (score, proj, reason)

    if best is None:
        return ProjectSuggestion(None, None, None, 0.0)
    return ProjectSuggestion(
        project_id=best[1].id,
        project_name=best[1].name,
        match_reason=best[2],
        confidence=best[0],
    )


def _infer_due_date(text: str, anchor: datetime | None) -> datetime | None:
    base = anchor or datetime.now(UTC)
    iso_match = _ISO_DATE_RE.search(text)
    if iso_match:
        try:
            dt = datetime.fromisoformat(iso_match.group(1))
            return dt.replace(hour=17, minute=0, tzinfo=UTC)
        except ValueError:
            pass

    lower = text.lower()
    if "today" in lower or "eod" in lower or "end of day" in lower:
        return base.astimezone(UTC).replace(hour=17, minute=0, second=0, microsecond=0)
    if "tomorrow" in lower:
        return (base.astimezone(UTC) + timedelta(days=1)).replace(
            hour=17, minute=0, second=0, microsecond=0
        )
    for day_name, weekday in _WEEKDAY_MAP.items():
        if re.search(rf"\b(?:by|on|this|next)\s+{day_name}\b", lower):
            days_ahead = (weekday - base.astimezone(UTC).weekday()) % 7
            if days_ahead == 0:
                days_ahead = 7
            return (base.astimezone(UTC) + timedelta(days=days_ahead)).replace(
                hour=17, minute=0, second=0, microsecond=0
            )
    return None


def extract_candidate_from_email(message: NormalizedGmailMessage) -> ExtractedTaskCandidate | None:
    """Extract at most one evidence-backed candidate task when explicit action cues exist."""
    combined = f"{message.subject}\n{message.body_excerpt or message.snippet}".strip()
    if not combined:
        return None

    sentences = [
        seg.strip()
        for seg in re.split(r"(?<=[.!?])\s+|\n+", combined)
        if seg.strip()
    ]
    matched_sentence: str | None = None
    best_confidence = 0.0
    matched_phrase: str | None = None

    for sentence in sentences:
        for pattern, base_conf, _label in _ACTION_PATTERNS:
            found = pattern.search(sentence)
            if found:
                candidate_phrase = found.group(0).strip(" :.-")
                if base_conf > best_confidence:
                    best_confidence = base_conf
                    matched_sentence = sentence
                    matched_phrase = candidate_phrase

    if matched_sentence is None or matched_phrase is None:
        return None

    title_raw = re.sub(r"^(?:hi|hello|hey|dear)\s+[^,]+,\s*", "", matched_phrase, flags=re.I)
    title_raw = re.sub(
        r"^(?:action required|action item|todo)\s*[:\-]?\s*",
        "",
        title_raw,
        flags=re.I,
    )
    title_clean = title_raw.strip(" .:-")
    if len(title_clean) < 8:
        title_clean = message.subject.strip()
    proposed_title = title_clean[0].upper() + title_clean[1:] if title_clean else message.subject
    proposed_title = proposed_title[:280]

    priority = "medium"
    if _URGENT_WORDS_RE.search(combined):
        priority = "urgent"
    elif _HIGH_WORDS_RE.search(combined):
        priority = "high"

    due_at = _infer_due_date(matched_sentence + " " + message.subject, message.received_at)
    excerpt = matched_sentence[:500]
    description = f"From Gmail message '{message.subject}' sent by {message.sender}."
    return ExtractedTaskCandidate(
        proposed_title=proposed_title,
        proposed_description=description,
        suggested_due_at=due_at,
        suggested_priority=priority,
        confidence=best_confidence,
        evidence_excerpt=excerpt,
    )


class ActionExtractionService:
    """Manages candidate task proposals, explicit confirmations, and explicit project links."""

    def __init__(self, *, db_manager: DatabaseManager) -> None:
        self._db = db_manager

    def propose_for_synced_email(
        self,
        *,
        session: Session,
        source_record: SourceRecord,
        normalized: NormalizedGmailMessage,
        suggestion: ProjectSuggestion,
    ) -> ProposedTask | None:
        """Create a pending ProposedTask if actionable cues exist and it is not duplicated."""
        candidate = extract_candidate_from_email(normalized)
        if candidate is None:
            return None

        existing = session.scalar(
            select(ProposedTask).where(
                ProposedTask.source_record_id == source_record.id,
                func.lower(ProposedTask.proposed_title) == candidate.proposed_title.lower(),
            )
        )
        if existing is not None:
            return None

        proposal = ProposedTask(
            source_record_id=source_record.id,
            message_external_id=normalized.external_id,
            subject=normalized.subject,
            proposed_title=candidate.proposed_title,
            proposed_description=candidate.proposed_description,
            suggested_due_at=candidate.suggested_due_at,
            suggested_priority=candidate.suggested_priority,
            suggested_project_id=suggestion.project_id,
            match_reason=suggestion.match_reason,
            confidence=candidate.confidence,
            extraction_method="rule_extracted",
            evidence_excerpt=candidate.evidence_excerpt,
            status="pending",
        )
        session.add(proposal)
        session.flush()
        return proposal

    def list_proposed_tasks(
        self,
        *,
        status_filter: str | None = "pending",
        limit: int = 50,
        offset: int = 0,
    ) -> ProposedTaskListResponse:
        """List candidate tasks extracted from Gmail awaiting confirmation or resolved."""
        try:
            with self._db.session_scope() as session:
                stmt = select(ProposedTask)
                count_stmt = select(func.count(ProposedTask.id))
                if status_filter and status_filter != "all":
                    stmt = stmt.where(ProposedTask.status == status_filter)
                    count_stmt = count_stmt.where(ProposedTask.status == status_filter)

                total = int(session.scalar(count_stmt) or 0)
                pending_count = int(
                    session.scalar(
                        select(func.count(ProposedTask.id)).where(ProposedTask.status == "pending")
                    )
                    or 0
                )
                rows = list(
                    session.scalars(
                        stmt.order_by(ProposedTask.created_at.desc())
                        .limit(limit)
                        .offset(offset)
                    ).all()
                )

                project_ids = {
                    row.suggested_project_id
                    for row in rows
                    if row.suggested_project_id is not None
                }
                project_names: dict[UUID, str] = {}
                if project_ids:
                    proj_rows = session.scalars(
                        select(Project).where(Project.id.in_(project_ids))
                    ).all()
                    project_names = {p.id: p.name for p in proj_rows}

                items = [self._to_proposed_record(row, project_names) for row in rows]
                return ProposedTaskListResponse(
                    items=items,
                    total=total,
                    pending_count=pending_count,
                )
        except SQLAlchemyError as exc:
            raise DatabaseUnavailableError(str(exc)) from exc

    def confirm_proposed_task(
        self,
        *,
        proposed_task_id: UUID,
        payload: ConfirmProposedTaskRequest,
    ) -> ProposedTaskRecord:
        """Explicitly confirm a ProposedTask into a canonical Task with EvidenceLink."""
        try:
            with self._db.session_scope() as session:
                proposed = session.get(ProposedTask, proposed_task_id)
                if proposed is None:
                    raise AtlasAPIError(
                        status_code=status.HTTP_404_NOT_FOUND,
                        code="proposed_task_not_found",
                        message="Proposed task was not found.",
                    )
                if proposed.status != "pending":
                    raise AtlasAPIError(
                        status_code=status.HTTP_409_CONFLICT,
                        code="proposed_task_already_resolved",
                        message=f"Proposed task is already {proposed.status}.",
                    )

                target_project_id = (
                    payload.project_id
                    if payload.project_id is not None
                    else proposed.suggested_project_id
                )
                project_names: dict[UUID, str] = {}
                if target_project_id is not None:
                    project = session.get(Project, target_project_id)
                    if project is None:
                        raise AtlasAPIError(
                            status_code=status.HTTP_404_NOT_FOUND,
                            code="project_not_found",
                            message="Target project does not exist.",
                        )
                    project_names[project.id] = project.name

                repo = KnowledgeRepository(session)
                title = (payload.title or proposed.proposed_title).strip()
                description = (
                    payload.description
                    if payload.description is not None
                    else proposed.proposed_description
                )
                priority = payload.priority or proposed.suggested_priority
                due_at = (
                    payload.due_at
                    if payload.due_at is not None
                    else proposed.suggested_due_at
                )

                task = repo.create_task(
                    title=title,
                    description=description,
                    status="todo",
                    priority=priority,
                    due_at=due_at,
                    project_id=target_project_id,
                    source_record_id=proposed.source_record_id,
                )
                repo.create_evidence_link(
                    record_type="task",
                    record_id=task.id,
                    source_record_id=proposed.source_record_id,
                    excerpt_ref=proposed.evidence_excerpt[:200],
                    extraction_method=proposed.extraction_method or "rule_extracted",
                    confidence=proposed.confidence,
                    is_derived=True,
                )
                proposed.status = "confirmed"
                proposed.confirmed_task_id = task.id
                proposed.suggested_project_id = target_project_id

                session.add(
                    AuditEvent(
                        event_type="proposed_task.confirmed",
                        status="success",
                        summary=f"Confirmed proposed email task '{title}' into task {task.id}.",
                        details_json={
                            "proposed_task_id": str(proposed.id),
                            "task_id": str(task.id),
                            "source_record_id": str(proposed.source_record_id),
                        },
                    )
                )
                session.flush()
                return self._to_proposed_record(proposed, project_names)
        except SQLAlchemyError as exc:
            raise DatabaseUnavailableError(str(exc)) from exc

    def dismiss_proposed_task(self, *, proposed_task_id: UUID) -> ProposedTaskRecord:
        """Dismiss a candidate task proposal so it will not be promoted into canonical tasks."""
        try:
            with self._db.session_scope() as session:
                proposed = session.get(ProposedTask, proposed_task_id)
                if proposed is None:
                    raise AtlasAPIError(
                        status_code=status.HTTP_404_NOT_FOUND,
                        code="proposed_task_not_found",
                        message="Proposed task was not found.",
                    )
                if proposed.status == "confirmed":
                    raise AtlasAPIError(
                        status_code=status.HTTP_409_CONFLICT,
                        code="proposed_task_already_resolved",
                        message="Cannot dismiss an already confirmed task.",
                    )
                proposed.status = "dismissed"
                session.add(
                    AuditEvent(
                        event_type="proposed_task.dismissed",
                        status="success",
                        summary=f"Dismissed proposed email task '{proposed.proposed_title}'.",
                        details_json={
                            "proposed_task_id": str(proposed.id),
                            "message_external_id": proposed.message_external_id,
                        },
                    )
                )
                session.flush()
                project_names: dict[UUID, str] = {}
                if proposed.suggested_project_id:
                    proj = session.get(Project, proposed.suggested_project_id)
                    if proj:
                        project_names[proj.id] = proj.name
                return self._to_proposed_record(proposed, project_names)
        except SQLAlchemyError as exc:
            raise DatabaseUnavailableError(str(exc)) from exc

    def link_email_to_project(
        self,
        *,
        source_record_id: UUID,
        project_id: UUID | None,
    ) -> GoogleEmailMessageRecord:
        """Explicitly link (or unlink when project_id=None) a synced email to an ATLAS Project."""
        try:
            with self._db.session_scope() as session:
                src = session.get(SourceRecord, source_record_id)
                if src is None or src.source_type != "gmail":
                    raise AtlasAPIError(
                        status_code=status.HTTP_404_NOT_FOUND,
                        code="email_source_not_found",
                        message="Synced Gmail message was not found.",
                    )
                project_names: dict[UUID, str] = {}
                project_name: str | None = None
                if project_id is not None:
                    proj = session.get(Project, project_id)
                    if proj is None:
                        raise AtlasAPIError(
                            status_code=status.HTTP_404_NOT_FOUND,
                            code="project_not_found",
                            message="Target project does not exist.",
                        )
                    project_name = proj.name
                    project_names[proj.id] = proj.name

                mapping = session.scalar(
                    select(ExternalObjectMap).where(
                        ExternalObjectMap.provider == "google",
                        ExternalObjectMap.object_type == "gmail_message",
                        ExternalObjectMap.source_record_id == src.id,
                    )
                )
                if mapping is not None:
                    mapping.local_project_id = project_id

                meta = dict(src.metadata_json or {})
                meta["linked_project_id"] = str(project_id) if project_id else None
                meta["linked_project_name"] = project_name
                src.metadata_json = meta
                session.flush()
                return email_source_to_record(src, mapping, project_names=project_names)
        except SQLAlchemyError as exc:
            raise DatabaseUnavailableError(str(exc)) from exc

    def link_event_to_project(
        self,
        *,
        event_id: UUID,
        project_id: UUID | None,
    ) -> GoogleCalendarEventRecord:
        """Explicitly link (or unlink) a synced calendar event to an ATLAS Project."""
        try:
            with self._db.session_scope() as session:
                ev = session.get(CalendarEvent, event_id)
                if ev is None:
                    raise AtlasAPIError(
                        status_code=status.HTTP_404_NOT_FOUND,
                        code="calendar_event_not_found",
                        message="Calendar event was not found.",
                    )
                project_name: str | None = None
                if project_id is not None:
                    proj = session.get(Project, project_id)
                    if proj is None:
                        raise AtlasAPIError(
                            status_code=status.HTTP_404_NOT_FOUND,
                            code="project_not_found",
                            message="Target project does not exist.",
                        )
                    project_name = proj.name

                ev.project_id = project_id
                if ev.external_id:
                    mapping = session.scalar(
                        select(ExternalObjectMap).where(
                            ExternalObjectMap.provider == "google",
                            ExternalObjectMap.object_type == "calendar_event",
                            ExternalObjectMap.external_id == ev.external_id,
                        )
                    )
                    if mapping is not None:
                        mapping.local_project_id = project_id

                src = (
                    session.get(SourceRecord, ev.source_record_id)
                    if ev.source_record_id
                    else None
                )
                session.flush()
                meta = dict(src.metadata_json or {}) if src and src.metadata_json else {}
                sug_id_raw = meta.get("suggested_project_id")
                sug_id = UUID(str(sug_id_raw)) if sug_id_raw else None
                return GoogleCalendarEventRecord(
                    id=ev.id,
                    source_record_id=ev.source_record_id,
                    external_id=ev.external_id or str(ev.id),
                    title=ev.title,
                    description=meta.get("description"),
                    start_at=as_utc(ev.start_at),
                    end_at=as_utc(ev.end_at),
                    timezone=ev.timezone_name,
                    is_all_day=ev.all_day,
                    location=ev.location,
                    html_url=ev.html_url,
                    recurrence_rule=ev.recurrence_rule,
                    status=ev.status,
                    attendees=[str(a) for a in meta.get("attendees", []) if a],
                    linked_project_id=ev.project_id,
                    linked_project_name=project_name,
                    suggested_project_id=sug_id,
                    suggested_project_name=meta.get("suggested_project_name"),
                    match_reason=meta.get("match_reason"),
                )
        except SQLAlchemyError as exc:
            raise DatabaseUnavailableError(str(exc)) from exc

    @staticmethod
    def _to_proposed_record(
        row: ProposedTask,
        project_names: dict[UUID, str],
    ) -> ProposedTaskRecord:
        priority = row.suggested_priority
        if priority not in {"low", "medium", "high", "urgent"}:
            priority = "medium"
        status_val = row.status
        if status_val not in {"pending", "confirmed", "dismissed"}:
            status_val = "pending"
        return ProposedTaskRecord(
            id=row.id,
            source_record_id=row.source_record_id,
            message_external_id=row.message_external_id,
            subject=row.subject,
            proposed_title=row.proposed_title,
            proposed_description=row.proposed_description,
            suggested_due_at=row.suggested_due_at,
            suggested_priority=priority,  # type: ignore[arg-type]
            suggested_project_id=row.suggested_project_id,
            suggested_project_name=(
                project_names.get(row.suggested_project_id)
                if row.suggested_project_id
                else None
            ),
            match_reason=row.match_reason,
            confidence=float(row.confidence),
            extraction_method=row.extraction_method,
            evidence_excerpt=row.evidence_excerpt,
            status=status_val,  # type: ignore[arg-type]
            confirmed_task_id=row.confirmed_task_id,
            created_at=row.created_at,
            updated_at=row.updated_at,
        )


def email_source_to_record(
    src: SourceRecord,
    mapping: ExternalObjectMap | None,
    *,
    project_names: dict[UUID, str],
) -> GoogleEmailMessageRecord:
    """Convert persisted Gmail SourceRecord + ExternalObjectMap into API response record."""
    meta = dict(src.metadata_json or {})
    linked_id = mapping.local_project_id if mapping else None
    if linked_id is None and meta.get("linked_project_id"):
        try:
            linked_id = UUID(str(meta["linked_project_id"]))
        except ValueError:
            linked_id = None

    sug_id_raw = meta.get("suggested_project_id")
    sug_id: UUID | None = None
    if sug_id_raw:
        try:
            sug_id = UUID(str(sug_id_raw))
        except ValueError:
            sug_id = None

    received_at: datetime | None = src.source_updated_at
    if received_at is None and isinstance(meta.get("received_at"), str):
        try:
            received_at = datetime.fromisoformat(meta["received_at"])
        except ValueError:
            received_at = None

    return GoogleEmailMessageRecord(
        source_record_id=src.id,
        external_id=src.external_id or str(src.id),
        thread_id=meta.get("thread_id"),
        subject=src.title or str(meta.get("subject") or "(No subject)"),
        sender=str(meta.get("sender") or "Unknown sender"),
        recipients=[str(r) for r in meta.get("recipients", []) if r],
        received_at=received_at,
        snippet=str(meta.get("snippet") or ""),
        body_excerpt=str(meta.get("body_excerpt") or meta.get("snippet") or ""),
        labels=[str(lbl) for lbl in meta.get("labels", []) if lbl],
        has_attachments=bool(meta.get("has_attachments", False)),
        is_unread=bool(meta.get("is_unread", False)),
        linked_project_id=linked_id,
        linked_project_name=(
            project_names.get(linked_id)
            if linked_id
            else meta.get("linked_project_name")
        ),
        suggested_project_id=sug_id,
        suggested_project_name=(
            project_names.get(sug_id) if sug_id else meta.get("suggested_project_name")
        ),
        match_reason=meta.get("match_reason"),
        html_url=src.uri or meta.get("html_url"),
        freshness_status=src.freshness_status,
    )
