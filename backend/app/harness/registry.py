"""Startup-frozen tool allow-list registry and safe initial local tools."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from app.database.engine import DatabaseManager
from app.harness.definitions import (
    ToolDefinition,
    ToolDefinitionPublic,
    ToolExecutionContext,
    ToolHandlerResult,
)
from app.repositories.documents import DocumentRepository
from app.repositories.knowledge import KnowledgeRepository


class HarnessEchoInput(BaseModel):
    """Schema for the harmless Phase 07 echo diagnostic tool."""

    model_config = ConfigDict(extra="forbid")

    message: str = Field(min_length=1, max_length=300)


class WorkspaceOverviewInput(BaseModel):
    """Schema for the safe read-only workspace summary tool."""

    model_config = ConfigDict(extra="forbid")

    include_documents: bool = True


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


def build_default_tool_registry(db_manager: DatabaseManager) -> ToolRegistry:
    """Construct the frozen Phase 07 default registry with harmless read-only tools only."""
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

    registry.freeze()
    return registry
