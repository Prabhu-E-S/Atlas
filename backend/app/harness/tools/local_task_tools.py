"""Safe local-only Phase 12 harness tools for tasks, notes, and unsent drafts."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Literal
from uuid import UUID

from fastapi import status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from app.core.errors import AtlasAPIError
from app.database.engine import DatabaseManager
from app.database.models.actions import LocalActionArtifactRow
from app.database.models.knowledge import Project, Task
from app.harness.definitions import ToolDefinition, ToolExecutionContext, ToolHandlerResult
from app.harness.registry import ToolRegistry
from app.repositories.knowledge import KnowledgeRepository


class CreateLocalTaskInput(BaseModel):
    """Input schema for creating a local reversible ATLAS Task."""

    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=300)
    description: str | None = Field(default=None, max_length=2000)
    priority: Literal["low", "medium", "high", "urgent"] = "medium"
    due_at: datetime | None = None
    project_id: UUID | None = None
    source_record_id: UUID | None = None
    source_note: str | None = Field(default=None, max_length=400)
    idempotency_key: str | None = Field(default=None, max_length=128)


class UpdateLocalTaskStatusInput(BaseModel):
    """Input schema for updating a local ATLAS Task's status."""

    model_config = ConfigDict(extra="forbid")

    task_id: UUID
    status: Literal["todo", "in_progress", "blocked", "done", "cancelled"]
    note: str | None = Field(default=None, max_length=500)
    idempotency_key: str | None = Field(default=None, max_length=128)


class SaveLocalNoteInput(BaseModel):
    """Input schema for persisting a local Markdown/text workspace note."""

    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=300)
    body: str = Field(min_length=1, max_length=8000)
    project_id: UUID | None = None
    task_id: UUID | None = None
    idempotency_key: str | None = Field(default=None, max_length=128)


class PrepareUnsentDraftInput(BaseModel):
    """Input schema for saving an unsent draft locally for human review (never sends)."""

    model_config = ConfigDict(extra="forbid")

    recipient: str = Field(min_length=3, max_length=320)
    subject: str = Field(min_length=1, max_length=300)
    body: str = Field(min_length=1, max_length=8000)
    channel: Literal["email", "message"] = "email"
    project_id: UUID | None = None
    task_id: UUID | None = None
    idempotency_key: str | None = Field(default=None, max_length=128)


def register_local_task_tools(registry: ToolRegistry, db_manager: DatabaseManager) -> None:
    """Register Phase 12 local_write tools before startup registry freeze."""

    def _create_local_task_handler(
        args: BaseModel, context: ToolExecutionContext
    ) -> ToolHandlerResult:
        del context
        assert isinstance(args, CreateLocalTaskInput)
        health = db_manager.check_health()
        if health.status != "reachable" or not health.context_schema_ready:
            raise AtlasAPIError(
                code="database_unavailable",
                message=health.detail,
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

        with db_manager.session_scope() as session:
            repo = KnowledgeRepository(session)
            if args.project_id is not None and session.get(Project, args.project_id) is None:
                raise AtlasAPIError(
                    code="project_not_found",
                    message="Target project does not exist.",
                    status_code=status.HTTP_404_NOT_FOUND,
                )

            idemp_ext = f"action_task:{args.idempotency_key}" if args.idempotency_key else None
            resolved_src_id = args.source_record_id
            if idemp_ext is not None:
                src = repo.upsert_source_record(
                    source_type="manual",
                    external_id=idemp_ext,
                    title=args.title.strip(),
                    metadata={
                        "source_note": args.source_note,
                        "idempotency_key": args.idempotency_key,
                    },
                )
                existing_task = session.scalar(
                    select(Task).where(Task.source_record_id == src.id).limit(1)
                )
                if existing_task is not None:
                    return ToolHandlerResult(
                        data={
                            "task_id": str(existing_task.id),
                            "title": existing_task.title,
                            "status": existing_task.status,
                            "priority": existing_task.priority,
                            "deduplicated": True,
                        },
                        source_refs=[f"atlas://tasks/{existing_task.id}"],
                    )
                if resolved_src_id is None:
                    resolved_src_id = src.id
            elif resolved_src_id is None and args.source_note:
                src = repo.upsert_source_record(
                    source_type="manual",
                    external_id=f"task_note:{datetime.now(UTC).timestamp()}",
                    title=args.source_note[:120],
                    metadata={"note": args.source_note},
                )
                resolved_src_id = src.id

            task = repo.create_task(
                title=args.title.strip(),
                description=args.description.strip() if args.description else None,
                status="todo",
                priority=args.priority,
                due_at=args.due_at,
                project_id=args.project_id,
                source_record_id=resolved_src_id,
            )
            if resolved_src_id is not None:
                repo.create_evidence_link(
                    record_type="task",
                    record_id=task.id,
                    source_record_id=resolved_src_id,
                    excerpt_ref=(args.source_note or args.title)[:200],
                    extraction_method="manual",
                    confidence=1.0,
                    is_derived=False,
                )
            ref = f"atlas://tasks/{task.id}"
            return ToolHandlerResult(
                data={
                    "task_id": str(task.id),
                    "title": task.title,
                    "status": task.status,
                    "priority": task.priority,
                    "project_id": str(task.project_id) if task.project_id else None,
                    "deduplicated": False,
                },
                source_refs=[ref],
            )

    def _update_local_task_status_handler(
        args: BaseModel, context: ToolExecutionContext
    ) -> ToolHandlerResult:
        del context
        assert isinstance(args, UpdateLocalTaskStatusInput)
        health = db_manager.check_health()
        if health.status != "reachable" or not health.context_schema_ready:
            raise AtlasAPIError(
                code="database_unavailable",
                message=health.detail,
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

        with db_manager.session_scope() as session:
            task = session.get(Task, args.task_id)
            if task is None:
                raise AtlasAPIError(
                    code="task_not_found",
                    message=f"Task '{args.task_id}' was not found.",
                    status_code=status.HTTP_404_NOT_FOUND,
                )
            previous_status = task.status
            task.status = args.status
            task.updated_at = datetime.now(UTC)
            if args.note:
                prefix = f"[{args.status}] {args.note.strip()}"
                task.description = (
                    f"{task.description}\n\n{prefix}" if task.description else prefix
                )
            session.flush()
            ref = f"atlas://tasks/{task.id}"
            return ToolHandlerResult(
                data={
                    "task_id": str(task.id),
                    "title": task.title,
                    "previous_status": previous_status,
                    "status": task.status,
                },
                source_refs=[ref],
            )

    def _save_local_note_handler(
        args: BaseModel, context: ToolExecutionContext
    ) -> ToolHandlerResult:
        del context
        assert isinstance(args, SaveLocalNoteInput)
        health = db_manager.check_health()
        if health.status != "reachable" or not health.actions_schema_ready:
            raise AtlasAPIError(
                code="database_unavailable",
                message=health.detail,
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

        with db_manager.session_scope() as session:
            if args.idempotency_key:
                existing = session.scalar(
                    select(LocalActionArtifactRow).where(
                        LocalActionArtifactRow.idempotency_key == args.idempotency_key
                    )
                )
                if existing is not None:
                    return ToolHandlerResult(
                        data={
                            "artifact_id": str(existing.id),
                            "title": existing.title,
                            "status": existing.status,
                            "deduplicated": True,
                        },
                        source_refs=[f"atlas://notes/{existing.id}"],
                    )

            repo = KnowledgeRepository(session)
            src = repo.upsert_source_record(
                source_type="manual",
                external_id=f"local_note:{args.idempotency_key or datetime.now(UTC).timestamp()}",
                title=args.title.strip(),
                metadata={"artifact_type": "local_note", "excerpt": args.body.strip()[:400]},
            )
            artifact = LocalActionArtifactRow(
                artifact_type="local_note",
                title=args.title.strip(),
                body=args.body.strip(),
                status="saved",
                project_id=args.project_id,
                task_id=args.task_id,
                source_record_id=src.id,
                idempotency_key=args.idempotency_key,
            )
            session.add(artifact)
            session.flush()
            ref = f"atlas://notes/{artifact.id}"
            return ToolHandlerResult(
                data={
                    "artifact_id": str(artifact.id),
                    "source_record_id": str(src.id),
                    "title": artifact.title,
                    "status": artifact.status,
                    "deduplicated": False,
                },
                source_refs=[ref],
            )

    def _prepare_unsent_draft_handler(
        args: BaseModel, context: ToolExecutionContext
    ) -> ToolHandlerResult:
        del context
        assert isinstance(args, PrepareUnsentDraftInput)
        health = db_manager.check_health()
        if health.status != "reachable" or not health.actions_schema_ready:
            raise AtlasAPIError(
                code="database_unavailable",
                message=health.detail,
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

        with db_manager.session_scope() as session:
            if args.idempotency_key:
                existing = session.scalar(
                    select(LocalActionArtifactRow).where(
                        LocalActionArtifactRow.idempotency_key == args.idempotency_key
                    )
                )
                if existing is not None:
                    return ToolHandlerResult(
                        data={
                            "artifact_id": str(existing.id),
                            "recipient": existing.recipient,
                            "subject": existing.title,
                            "status": existing.status,
                            "external_sent": False,
                            "deduplicated": True,
                        },
                        source_refs=[f"atlas://drafts/{existing.id}"],
                    )

            repo = KnowledgeRepository(session)
            src = repo.upsert_source_record(
                source_type="manual",
                external_id=f"unsent_draft:{args.idempotency_key or datetime.now(UTC).timestamp()}",
                title=args.subject.strip(),
                metadata={
                    "artifact_type": "unsent_draft",
                    "recipient": args.recipient.strip(),
                    "channel": args.channel,
                    "external_sent": False,
                },
            )
            artifact = LocalActionArtifactRow(
                artifact_type="unsent_draft",
                title=args.subject.strip(),
                body=args.body.strip(),
                recipient=args.recipient.strip(),
                channel=args.channel,
                status="unsent_review",
                project_id=args.project_id,
                task_id=args.task_id,
                source_record_id=src.id,
                idempotency_key=args.idempotency_key,
            )
            session.add(artifact)
            session.flush()
            return ToolHandlerResult(
                data={
                    "artifact_id": str(artifact.id),
                    "recipient": artifact.recipient,
                    "subject": artifact.title,
                    "channel": artifact.channel,
                    "status": artifact.status,
                    "external_sent": False,
                    "notice": "Saved locally for review only; external sending is disabled.",
                    "deduplicated": False,
                },
                source_refs=[f"atlas://drafts/{artifact.id}"],
            )

    registry.register(
        ToolDefinition(
            name="create_local_task",
            description="Create a reversible local ATLAS task with source provenance.",
            input_schema=CreateLocalTaskInput,
            permission_class="local_write",
            timeout_seconds=6.0,
            max_output_chars=4096,
            idempotent=False,
            owner="action_execution",
            handler=_create_local_task_handler,
        )
    )
    registry.register(
        ToolDefinition(
            name="update_local_task_status",
            description="Update a local ATLAS task status safely and record change history.",
            input_schema=UpdateLocalTaskStatusInput,
            permission_class="local_write",
            timeout_seconds=5.0,
            max_output_chars=4096,
            idempotent=False,
            owner="action_execution",
            handler=_update_local_task_status_handler,
        )
    )
    registry.register(
        ToolDefinition(
            name="save_local_note",
            description="Save a local workspace note linked to an optional project or task.",
            input_schema=SaveLocalNoteInput,
            permission_class="local_write",
            timeout_seconds=6.0,
            max_output_chars=4096,
            idempotent=False,
            owner="action_execution",
            handler=_save_local_note_handler,
        )
    )
    registry.register(
        ToolDefinition(
            name="prepare_unsent_draft",
            description=(
                "Prepare a local-only unsent email/message draft for human review (never sends)."
            ),
            input_schema=PrepareUnsentDraftInput,
            permission_class="local_write",
            timeout_seconds=6.0,
            max_output_chars=4096,
            idempotent=False,
            owner="action_execution",
            handler=_prepare_unsent_draft_handler,
        )
    )
