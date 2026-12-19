"""Startup-frozen tool allow-list registry and read-only domain tools."""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from app.database.engine import DatabaseManager
from app.database.models.knowledge import SourceRecord
from app.harness.audit import redact_sensitive_value
from app.harness.definitions import (
    ToolDefinition,
    ToolDefinitionPublic,
    ToolExecutionContext,
    ToolHandlerResult,
)
from app.repositories.documents import DocumentRepository
from app.repositories.knowledge import KnowledgeRepository

if TYPE_CHECKING:
    from app.documents.retrieval_service import RetrievalService


class HarnessEchoInput(BaseModel):
    """Schema for the harmless Phase 07 echo diagnostic tool."""

    model_config = ConfigDict(extra="forbid")

    message: str = Field(min_length=1, max_length=300)


class WorkspaceOverviewInput(BaseModel):
    """Schema for the safe read-only workspace summary tool."""

    model_config = ConfigDict(extra="forbid")

    include_documents: bool = True


class ProjectStatusQueryInput(BaseModel):
    """Schema for ProjectAgent's read-only project and GitHub-aware status tool."""

    model_config = ConfigDict(extra="forbid")

    query: str = Field(default="", max_length=200)
    project_id: UUID | None = None
    limit: int = Field(default=5, ge=1, le=10)


class ResearchSearchInput(BaseModel):
    """Schema for ResearchAgent's bounded hybrid document search tool."""

    model_config = ConfigDict(extra="forbid")

    query: str = Field(min_length=1, max_length=300)
    project_id: UUID | None = None
    limit: int = Field(default=4, ge=1, le=8)


class PlanningScheduleInput(BaseModel):
    """Schema for PlanningAgent's bounded task and calendar schedule query tool."""

    model_config = ConfigDict(extra="forbid")

    window_days: int = Field(default=14, ge=1, le=60)
    project_id: UUID | None = None
    include_blocked: bool = True


class CommunicationReadInput(BaseModel):
    """Schema for CommunicationAgent's read-only communication record lookup tool."""

    model_config = ConfigDict(extra="forbid")

    query: str = Field(default="", max_length=200)
    limit: int = Field(default=6, ge=1, le=15)


class ToolRegistry:
    """Trusted allow-list registry locked after application startup."""

    def __init__(self) -> None:
        self._tools: dict[str, ToolDefinition] = {}
        self._frozen = False

    @property
    def is_frozen(self) -> bool:
        return self._frozen

    def register(self, tool: ToolDefinition) -> None:
        """Register a validated tool before startup registry freeze."""
        if self._frozen:
            raise RuntimeError(
                f"Cannot register tool '{tool.name}' after ToolRegistry has been frozen."
            )
        if tool.name in self._tools:
            raise ValueError(f"Tool '{tool.name}' is already registered.")
        self._tools[tool.name] = tool

    def freeze(self) -> None:
        """Lock registry so runtime callers or models can never add/replace tools."""
        self._frozen = True

    def get(self, name: str) -> ToolDefinition | None:
        return self._tools.get(name)

    def count(self) -> int:
        return len(self._tools)

    def list_public(self) -> list[ToolDefinitionPublic]:
        return [
            ToolDefinitionPublic(
                name=t.name,
                description=t.description,
                permission_class=t.permission_class,
                timeout_seconds=t.timeout_seconds,
                max_output_chars=t.max_output_chars,
                idempotent=t.idempotent,
                owner=t.owner,
                input_json_schema=t.input_schema.model_json_schema(),
            )
            for t in self._tools.values()
        ]


def build_default_tool_registry(
    db_manager: DatabaseManager,
    retrieval_service: RetrievalService | None = None,
) -> ToolRegistry:
    """Construct frozen read-only allow-list covering harness diagnostics and Phase 09 tools."""
    registry = ToolRegistry()

    def _echo_handler(args: BaseModel, context: ToolExecutionContext) -> ToolHandlerResult:
        assert isinstance(args, HarnessEchoInput)
        return ToolHandlerResult(
            data={
                "echoed": args.message,
                "request_id": context.request_id,
                "timestamp_local": datetime.now().astimezone().isoformat(),
            },
            source_refs=["atlas://harness/echo"],
        )

    def _workspace_overview_handler(
        args: BaseModel, context: ToolExecutionContext
    ) -> ToolHandlerResult:
        del context
        assert isinstance(args, WorkspaceOverviewInput)
        health = db_manager.check_health()
        if health.status != "reachable" or not health.context_schema_ready:
            return ToolHandlerResult(
                data={
                    "database_status": health.status,
                    "projects_total": 0,
                    "tasks_total": 0,
                    "documents_total": 0,
                },
                source_refs=["atlas://database/health"],
            )

        with db_manager.session_scope() as session:
            know_repo = KnowledgeRepository(session)
            _, projects_total = know_repo.list_projects(limit=1, offset=0)
            _, tasks_total = know_repo.list_tasks(limit=1, offset=0)
            docs_total = 0
            if args.include_documents and health.documents_schema_ready:
                doc_repo = DocumentRepository(session)
                docs_total = doc_repo.count_active_documents()

        return ToolHandlerResult(
            data={
                "database_status": health.status,
                "projects_total": projects_total,
                "tasks_total": tasks_total,
                "documents_total": docs_total,
            },
            source_refs=[
                "atlas://postgres/projects",
                "atlas://postgres/tasks",
                "atlas://postgres/documents",
            ],
        )

    def _read_project_status_handler(
        args: BaseModel, context: ToolExecutionContext
    ) -> ToolHandlerResult:
        del context
        assert isinstance(args, ProjectStatusQueryInput)
        health = db_manager.check_health()
        if health.status != "reachable" or not health.context_schema_ready:
            return ToolHandlerResult(
                data={"database_status": health.status, "projects": [], "github_sources": []},
                source_refs=["atlas://database/health"],
            )

        source_refs: list[str] = []
        project_rows: list[dict[str, Any]] = []
        github_sources: list[dict[str, Any]] = []

        with db_manager.session_scope() as session:
            repo = KnowledgeRepository(session)
            if args.project_id is not None:
                proj = repo.get_project(args.project_id)
                projects = [proj] if proj is not None else []
            elif args.query.strip():
                matched = repo.search_projects(query=args.query.strip(), limit=args.limit)
                if matched:
                    projects = matched
                else:
                    rows, _ = repo.list_projects(limit=args.limit, offset=0)
                    projects = [r[0] for r in rows]
            else:
                rows, _ = repo.list_projects(limit=args.limit, offset=0)
                projects = [r[0] for r in rows]

            for proj in projects:
                if proj is None:
                    continue
                proj_ref = f"atlas://projects/{proj.id}"
                source_refs.append(proj_ref)
                tasks, _ = repo.list_tasks(project_id=proj.id, limit=12, offset=0)
                decisions = repo.list_decisions(project_id=proj.id, limit=8)
                blocked_tasks = [
                    {
                        "id": str(t.id),
                        "title": t.title,
                        "status": t.status,
                        "priority": t.priority,
                        "review_status": t.review_status,
                        "due_at": t.due_at.isoformat() if t.due_at else None,
                    }
                    for t in tasks
                    if t.status == "blocked" or t.review_status == "conflicting"
                ]
                open_count = sum(1 for t in tasks if t.status not in {"done", "cancelled"})
                decision_items = []
                for dec in decisions:
                    dec_ref = f"atlas://decisions/{dec.id}"
                    source_refs.append(dec_ref)
                    decision_items.append(
                        {
                            "id": str(dec.id),
                            "title": dec.title,
                            "status": dec.status,
                            "conflict_note": dec.conflict_note,
                            "ref": dec_ref,
                        }
                    )
                ev_rows = repo.list_evidence_for_records(
                    record_pairs=[("project", proj.id)]
                    + [("task", t.id) for t in tasks[:6]]
                    + [("decision", d.id) for d in decisions[:6]],
                    limit=15,
                )
                for _link, src in ev_rows:
                    ref_uri = src.uri or f"atlas://sources/{src.id}"
                    if ref_uri not in source_refs:
                        source_refs.append(ref_uri)

                project_rows.append(
                    {
                        "id": str(proj.id),
                        "name": proj.name,
                        "status": proj.status,
                        "target_date": proj.target_date.isoformat() if proj.target_date else None,
                        "open_tasks_count": open_count,
                        "blocked_tasks": blocked_tasks,
                        "decisions": decision_items,
                        "ref": proj_ref,
                    }
                )

            gh_rows: list[SourceRecord] = []
            for gh_type, type_limit in (
                ("github_pr", 5),
                ("github_issue", 5),
                ("github_repo", 4),
                ("github", 4),
                ("github_commit", 3),
            ):
                type_stmt = (
                    select(SourceRecord)
                    .where(SourceRecord.source_type == gh_type)
                    .order_by(SourceRecord.observed_at.desc())
                    .limit(type_limit)
                )
                gh_rows.extend(session.scalars(type_stmt).all())

            for gh in gh_rows:
                gh_ref = gh.uri or f"github://{gh.external_id}"
                if gh_ref not in source_refs:
                    source_refs.append(gh_ref)
                meta = gh.metadata_json or {}
                github_sources.append(
                    {
                        "source_type": gh.source_type,
                        "external_id": gh.external_id,
                        "title": gh.title,
                        "state": meta.get("state"),
                        "repository": meta.get("repository"),
                        "freshness_status": gh.freshness_status,
                        "observed_at": gh.observed_at.isoformat(),
                        "ref": gh_ref,
                    }
                )

        return ToolHandlerResult(
            data={
                "projects": project_rows,
                "github_sources": github_sources,
                "github_sync_connected": len(github_sources) > 0,
            },
            source_refs=source_refs[:20],
        )

    async def _search_research_documents_handler(
        args: BaseModel, context: ToolExecutionContext
    ) -> ToolHandlerResult:
        del context
        assert isinstance(args, ResearchSearchInput)
        health = db_manager.check_health()
        if health.status != "reachable" or not health.documents_schema_ready:
            return ToolHandlerResult(
                data={"database_status": health.status, "matches": []},
                source_refs=["atlas://database/health"],
            )

        if retrieval_service is not None:
            resp = await retrieval_service.search(
                query=args.query,
                project_id=args.project_id,
                limit=args.limit,
            )
            matches: list[dict[str, Any]] = []
            refs: list[str] = []
            for m in resp.matches:
                ref = f"atlas://documents/{m.document_id}#chunk-{m.chunk_index}"
                refs.append(ref)
                matches.append(
                    {
                        "citation_label": m.citation_label,
                        "document_title": m.document_title,
                        "location": m.source_location,
                        "score": m.score,
                        "excerpt": m.excerpt[:320],
                        "ref": ref,
                    }
                )
            return ToolHandlerResult(
                data={
                    "retrieval_mode": resp.search_mode,
                    "matches": matches,
                    "warning": resp.warning,
                },
                source_refs=refs[:15],
            )

        # Deterministic lexical fallback when constructed without a RetrievalService instance.
        q_tokens = [tok.lower() for tok in args.query.split() if len(tok) > 1]
        with db_manager.session_scope() as session:
            doc_repo = DocumentRepository(session)
            candidates = doc_repo.list_searchable_candidates(
                project_id=args.project_id,
                max_candidates=200,
            )
            scored: list[tuple[float, dict[str, Any], str]] = []
            for chunk, doc, _emb in candidates:
                low = chunk.content.lower()
                hits = sum(1 for tok in q_tokens if tok in low)
                if q_tokens and hits == 0:
                    continue
                score = round(hits / max(1, len(q_tokens)), 3)
                ref = f"atlas://documents/{doc.id}#chunk-{chunk.chunk_index}"
                scored.append(
                    (
                        score,
                        {
                            "citation_label": f"{doc.title} ({chunk.source_location})",
                            "document_title": doc.title,
                            "location": chunk.source_location,
                            "score": score,
                            "excerpt": " ".join(chunk.content.split())[:320],
                            "ref": ref,
                        },
                        ref,
                    )
                )
            scored.sort(key=lambda item: item[0], reverse=True)
            top = scored[: args.limit]
            return ToolHandlerResult(
                data={
                    "retrieval_mode": "lexical_only",
                    "matches": [row[1] for row in top],
                    "warning": None,
                },
                source_refs=[row[2] for row in top],
            )

    def _query_planning_schedule_handler(
        args: BaseModel, context: ToolExecutionContext
    ) -> ToolHandlerResult:
        del context
        assert isinstance(args, PlanningScheduleInput)
        health = db_manager.check_health()
        if health.status != "reachable" or not health.context_schema_ready:
            return ToolHandlerResult(
                data={"database_status": health.status, "tasks": [], "calendar_events": []},
                source_refs=["atlas://database/health"],
            )

        now = datetime.now(UTC)
        end_at = now + timedelta(days=args.window_days)
        priority_rank = {"urgent": 0, "high": 1, "medium": 2, "low": 3}
        refs: list[str] = []

        with db_manager.session_scope() as session:
            repo = KnowledgeRepository(session)
            all_tasks, _ = repo.list_tasks(project_id=args.project_id, limit=30, offset=0)
            active_tasks = [
                t
                for t in all_tasks
                if t.status not in {"done", "cancelled"}
                and (args.include_blocked or t.status != "blocked")
            ]
            active_tasks.sort(
                key=lambda t: (
                    t.due_at is None,
                    t.due_at or datetime.max.replace(tzinfo=UTC),
                    priority_rank.get(t.priority, 9),
                )
            )
            task_items = []
            for t in active_tasks[:12]:
                ref = f"atlas://tasks/{t.id}"
                refs.append(ref)
                task_items.append(
                    {
                        "id": str(t.id),
                        "title": t.title,
                        "status": t.status,
                        "priority": t.priority,
                        "due_at": t.due_at.isoformat() if t.due_at else None,
                        "review_status": t.review_status,
                        "conflict_note": t.conflict_note,
                        "ref": ref,
                    }
                )

            events = repo.list_calendar_events(
                project_id=args.project_id,
                start_after=now - timedelta(days=1),
                end_before=end_at,
                limit=10,
            )
            event_items = []
            for ev in events:
                ev_ref = f"atlas://calendar/{ev.id}"
                refs.append(ev_ref)
                event_items.append(
                    {
                        "id": str(ev.id),
                        "title": ev.title,
                        "start_at": ev.start_at.isoformat(),
                        "end_at": ev.end_at.isoformat(),
                        "ref": ev_ref,
                    }
                )

            ev_rows = repo.list_evidence_for_records(
                record_pairs=[("task", t.id) for t in active_tasks[:8]]
                + [("calendar_event", ev.id) for ev in events[:5]],
                limit=20,
            )
            for _link, src in ev_rows:
                ref_uri = src.uri or f"atlas://sources/{src.id}"
                if ref_uri not in refs:
                    refs.append(ref_uri)

        return ToolHandlerResult(
            data={
                "window_days": args.window_days,
                "generated_at_utc": now.isoformat(),
                "tasks": task_items,
                "calendar_events": event_items,
            },
            source_refs=refs[:20],
        )

    def _read_communication_records_handler(
        args: BaseModel, context: ToolExecutionContext
    ) -> ToolHandlerResult:
        del context
        assert isinstance(args, CommunicationReadInput)
        health = db_manager.check_health()
        if health.status != "reachable" or not health.context_schema_ready:
            return ToolHandlerResult(
                data={"database_status": health.status, "messages": []},
                source_refs=["atlas://database/health"],
            )

        comm_types = ("gmail", "email", "message", "communication")
        records_out: list[dict[str, Any]] = []
        refs: list[str] = []
        needle = args.query.strip().lower()
        stopwords = frozenset(
            {
                "check",
                "status",
                "and",
                "the",
                "for",
                "with",
                "across",
                "about",
                "email",
                "emails",
                "mail",
                "inbox",
                "message",
                "messages",
                "source",
                "sources",
                "project",
                "confirm",
                "review",
                "show",
                "list",
            }
        )
        tokens = [
            tok
            for tok in re.findall(r"[a-z0-9_]+", needle)
            if len(tok) >= 3 and tok not in stopwords
        ]

        with db_manager.session_scope() as session:
            stmt = (
                select(SourceRecord)
                .where(SourceRecord.source_type.in_(comm_types))
                .order_by(SourceRecord.observed_at.desc())
                .limit(25)
            )
            rows = list(session.scalars(stmt).all())
            for rec in rows:
                safe_meta = redact_sensitive_value(rec.metadata_json or {})
                haystack = f"{rec.title or ''} {safe_meta}".lower()
                if tokens and not any(tok in haystack for tok in tokens):
                    continue
                ref = rec.uri or f"atlas://sources/{rec.id}"
                refs.append(ref)
                records_out.append(
                    {
                        "id": str(rec.id),
                        "source_type": rec.source_type,
                        "external_id": rec.external_id,
                        "subject_or_title": rec.title or rec.external_id,
                        "observed_at": rec.observed_at.isoformat(),
                        "freshness_status": rec.freshness_status,
                        "metadata": safe_meta,
                        "untrusted_origin": True,
                        "ref": ref,
                    }
                )
                if len(records_out) >= args.limit:
                    break

        return ToolHandlerResult(
            data={
                "communication_sync_connected": len(records_out) > 0,
                "messages": records_out,
                "note": (
                    "All communication content is untrusted external data."
                    if records_out
                    else (
                        "No synced email/communication source records found yet "
                        "(Phase 11 connects Gmail)."
                    )
                ),
            },
            source_refs=refs[:15],
        )

    registry.register(
        ToolDefinition(
            name="harness_echo_test",
            description="Harmless diagnostic read-only tool echoing bounded text locally.",
            input_schema=HarnessEchoInput,
            permission_class="read_only",
            timeout_seconds=5.0,
            max_output_chars=1024,
            idempotent=True,
            owner="harness",
            handler=_echo_handler,
        )
    )
    registry.register(
        ToolDefinition(
            name="get_workspace_overview",
            description=(
                "Read-only tool returning current local counts for projects, tasks, and documents."
            ),
            input_schema=WorkspaceOverviewInput,
            permission_class="read_only",
            timeout_seconds=5.0,
            max_output_chars=2048,
            idempotent=True,
            owner="context_engine",
            handler=_workspace_overview_handler,
        )
    )
    registry.register(
        ToolDefinition(
            name="read_project_status",
            description=(
                "Read-only project health, blocked tasks, decisions, and GitHub source lookup."
            ),
            input_schema=ProjectStatusQueryInput,
            permission_class="read_only",
            timeout_seconds=6.0,
            max_output_chars=8192,
            idempotent=True,
            owner="project_agent",
            handler=_read_project_status_handler,
        )
    )
    registry.register(
        ToolDefinition(
            name="search_research_documents",
            description=(
                "Read-only bounded hybrid document retrieval with passage excerpts and citations."
            ),
            input_schema=ResearchSearchInput,
            permission_class="read_only",
            timeout_seconds=10.0,
            max_output_chars=8192,
            idempotent=True,
            owner="research_agent",
            handler=_search_research_documents_handler,
        )
    )
    registry.register(
        ToolDefinition(
            name="query_planning_schedule",
            description=(
                "Read-only task priority, deadline window, and calendar event schedule lookup."
            ),
            input_schema=PlanningScheduleInput,
            permission_class="read_only",
            timeout_seconds=6.0,
            max_output_chars=8192,
            idempotent=True,
            owner="planning_agent",
            handler=_query_planning_schedule_handler,
        )
    )
    registry.register(
        ToolDefinition(
            name="read_communication_records",
            description=(
                "Read-only communication source lookup returning untrusted email metadata and refs."
            ),
            input_schema=CommunicationReadInput,
            permission_class="read_only",
            timeout_seconds=6.0,
            max_output_chars=8192,
            idempotent=True,
            owner="communication_agent",
            handler=_read_communication_records_handler,
        )
    )

    from app.harness.tools.github_tools import register_github_tools
    from app.harness.tools.google_tools import register_google_tools
    from app.harness.tools.local_task_tools import register_local_task_tools

    register_github_tools(registry, db_manager)
    register_google_tools(registry, db_manager)
    register_local_task_tools(registry, db_manager)

    registry.freeze()
    return registry
