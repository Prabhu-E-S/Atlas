"""Unified Phase 15 global search merging structured entities and document retrieval."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field
from sqlalchemy import or_, select

from app.database.engine import DatabaseManager
from app.database.models.integrations import IntegrationConnection
from app.database.models.knowledge import CalendarEvent, Decision, Project, SourceRecord, Task
from app.documents.retrieval_service import RetrievalService

SearchSourceType = Literal[
    "project",
    "task",
    "decision",
    "calendar_event",
    "email",
    "github",
    "document",
]


class GlobalSearchHit(BaseModel):
    """Single ranked cross-source result with provenance and navigation target."""

    id: str
    source_type: SearchSourceType
    title: str
    snippet: str
    score: float
    observed_at: datetime | None = None
    provenance: str
    route_id: Literal["projects", "tasks", "calendar", "inbox", "research"]


class GlobalSearchResponse(BaseModel):
    """Merged structured + document search results with honest source warnings."""

    query: str
    source_type: str | None = None
    items: list[GlobalSearchHit] = Field(default_factory=list)
    total: int = 0
    warnings: list[str] = Field(default_factory=list)


class GlobalSearchService:
    """Queries structured PostgreSQL records and local RAG chunks independently, then merges."""

    def __init__(
        self,
        *,
        db_manager: DatabaseManager,
        retrieval_service: RetrievalService,
    ) -> None:
        self._db = db_manager
        self._retrieval = retrieval_service

    async def search(
        self,
        *,
        query: str,
        source_type: SearchSourceType | None = None,
        limit: int = 20,
    ) -> GlobalSearchResponse:
        """Execute structured + document search and return provenance-labeled merged hits."""
        clean_q = query.strip()
        if not clean_q:
            return GlobalSearchResponse(query="", source_type=source_type)

        health = self._db.check_health()
        if health.status != "reachable" or not health.context_schema_ready:
            return GlobalSearchResponse(
                query=clean_q,
                source_type=source_type,
                warnings=[f"Database unavailable or schema incomplete: {health.detail}"],
            )

        hits: list[GlobalSearchHit] = []
        warnings: list[str] = []
        pattern = f"%{clean_q}%"
        q_low = clean_q.lower()

        with self._db.session_scope() as session:
            # 1. Projects
            if source_type in (None, "project"):
                projects = list(
                    session.scalars(
                        select(Project)
                        .where(
                            or_(
                                Project.name.ilike(pattern),
                                Project.description.ilike(pattern),
                            )
                        )
                        .limit(limit)
                    ).all()
                )
                for p in projects:
                    score = 1.0 if q_low in p.name.lower() else 0.72
                    hits.append(
                        GlobalSearchHit(
                            id=str(p.id),
                            source_type="project",
                            title=p.name,
                            snippet=(p.description or f"Project status: {p.status}")[:220],
                            score=score,
                            observed_at=p.updated_at,
                            provenance=f"atlas://projects/{p.id}",
                            route_id="projects",
                        )
                    )

            # 2. Tasks
            if source_type in (None, "task"):
                tasks = list(
                    session.scalars(
                        select(Task)
                        .where(
                            or_(
                                Task.title.ilike(pattern),
                                Task.description.ilike(pattern),
                            )
                        )
                        .limit(limit)
                    ).all()
                )
                for t in tasks:
                    score = 0.96 if q_low in t.title.lower() else 0.7
                    hits.append(
                        GlobalSearchHit(
                            id=str(t.id),
                            source_type="task",
                            title=t.title,
                            snippet=f"[{t.status} • {t.priority}] {(t.description or '')[:180]}",
                            score=score,
                            observed_at=t.updated_at,
                            provenance=f"atlas://tasks/{t.id}",
                            route_id="tasks",
                        )
                    )

            # 3. Decisions
            if source_type in (None, "decision"):
                decisions = list(
                    session.scalars(
                        select(Decision)
                        .where(
                            or_(
                                Decision.title.ilike(pattern),
                                Decision.decision_text.ilike(pattern),
                            )
                        )
                        .limit(limit)
                    ).all()
                )
                for d in decisions:
                    hits.append(
                        GlobalSearchHit(
                            id=str(d.id),
                            source_type="decision",
                            title=d.title,
                            snippet=f"[{d.status}] {d.decision_text[:180]}",
                            score=0.88 if q_low in d.title.lower() else 0.68,
                            observed_at=d.updated_at,
                            provenance=f"atlas://decisions/{d.id}",
                            route_id="projects",
                        )
                    )

            # 4. Calendar Events
            if source_type in (None, "calendar_event"):
                events = list(
                    session.scalars(
                        select(CalendarEvent)
                        .where(
                            or_(
                                CalendarEvent.title.ilike(pattern),
                                CalendarEvent.location.ilike(pattern),
                            )
                        )
                        .limit(limit)
                    ).all()
                )
                for ev in events:
                    hits.append(
                        GlobalSearchHit(
                            id=str(ev.id),
                            source_type="calendar_event",
                            title=ev.title,
                            snippet=(ev.location or f"Calendar event ({ev.timezone_name})")[:200],
                            score=0.9 if q_low in ev.title.lower() else 0.66,
                            observed_at=ev.start_at,
                            provenance=f"atlas://calendar/{ev.id}",
                            route_id="calendar",
                        )
                    )

            # 5. Synced Gmail & GitHub SourceRecords
            if source_type in (None, "email", "github"):
                wanted_types: list[str] = []
                if source_type in (None, "email"):
                    wanted_types.append("email")
                if source_type in (None, "github"):
                    wanted_types.extend(["github_repo", "github_issue", "github_pr"])
                srcs = list(
                    session.scalars(
                        select(SourceRecord)
                        .where(
                            SourceRecord.source_type.in_(wanted_types),
                            or_(
                                SourceRecord.title.ilike(pattern),
                                SourceRecord.external_id.ilike(pattern),
                            ),
                        )
                        .limit(limit)
                    ).all()
                )
                for sr in srcs:
                    is_mail = sr.source_type == "email"
                    hits.append(
                        GlobalSearchHit(
                            id=str(sr.id),
                            source_type="email" if is_mail else "github",
                            title=sr.title or sr.external_id,
                            snippet=f"{sr.source_type} • {sr.external_id}",
                            score=0.84,
                            observed_at=sr.source_updated_at or sr.observed_at,
                            provenance=f"{sr.source_type}://{sr.external_id}",
                            route_id="inbox" if is_mail else "projects",
                        )
                    )

            # Inspect integration status to explain disconnected/stale sources honestly
            if health.github_schema_ready or health.google_schema_ready:
                conns = {
                    c.provider: c
                    for c in session.scalars(select(IntegrationConnection)).all()
                }
                gh_conn = conns.get("github")
                if gh_conn is None or gh_conn.status != "connected":
                    warnings.append(
                        "GitHub is disconnected; live GitHub repositories/PRs are not synced."
                    )
                g_conn = conns.get("google")
                if g_conn is None or g_conn.status != "connected":
                    warnings.append(
                        "Google (Gmail & Calendar) is disconnected; live mail/events are inactive."
                    )

        # 6. Document Retrieval (separate path, merged cleanly)
        if source_type in (None, "document") and health.documents_schema_ready:
            try:
                doc_res = await self._retrieval.search(query=clean_q, limit=min(limit, 10))
                if doc_res.warning:
                    warnings.append(doc_res.warning)
                for chunk in doc_res.matches:
                    hits.append(
                        GlobalSearchHit(
                            id=str(chunk.chunk_id),
                            source_type="document",
                            title=chunk.document_title,
                            snippet=f"[{chunk.source_location}] {chunk.excerpt[:180]}",
                            score=min(0.99, float(chunk.score)),
                            observed_at=None,
                            provenance=f"document://{chunk.document_id}#{chunk.chunk_id}",
                            route_id="research",
                        )
                    )
            except Exception as exc:
                warnings.append(f"Document search degraded: {exc}")

        hits.sort(key=lambda h: h.score, reverse=True)
        bounded = hits[:limit]
        return GlobalSearchResponse(
            query=clean_q,
            source_type=source_type,
            items=bounded,
            total=len(bounded),
            warnings=warnings,
        )
