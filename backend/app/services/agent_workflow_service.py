"""Application service orchestrating LangGraph runs, streaming, interrupts, and resume."""

from __future__ import annotations

import asyncio
import time
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

from fastapi import status
from langgraph.errors import GraphRecursionError
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Command
from sqlalchemy import func, select

from app.core.errors import AtlasAPIError, DatabaseUnavailableError
from app.database.models.conversations import Conversation
from app.database.models.runtime import AgentRun
from app.harness.approval_service import ApprovalService
from app.services.model_service import format_sse_event
from app.workflows.checkpointer import WorkflowCheckpointerManager
from app.workflows.graph import build_atlas_workflow_graph
from app.workflows.nodes import WorkflowDependencies
from app.workflows.state import (
    AgentRunListResponse,
    AgentRunRecord,
    AgentWorkflowState,
    WorkflowRunStatus,
)


def _as_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def _to_run_record(row: AgentRun) -> AgentRunRecord:
    st: WorkflowRunStatus
    if row.status in ("running", "paused_approval", "completed", "failed", "rejected"):
        st = row.status  # type: ignore[assignment]
    else:
        st = "failed"
    return AgentRunRecord(
        id=row.id,
        request_id=row.request_id,
        conversation_id=row.conversation_id,
        graph_thread_id=row.graph_thread_id,
        user_request=row.user_request,
        intent=row.intent,
        selected_agent=row.selected_agent,
        status=st,
        pending_approval_id=row.pending_approval_id,
        plan_summary=list(row.plan_summary or []),
        delegated_agents=list(row.delegated_agents or []),
        agent_outputs=list(row.agent_outputs or []),
        disagreements=list(row.disagreements or []),
        workflow_events=list(row.workflow_events or []),
        final_response=row.final_response,
        error_code=row.error_code,
        step_count=row.step_count,
        started_at=_as_utc(row.started_at) or datetime.now(UTC),
        completed_at=_as_utc(row.completed_at),
        updated_at=_as_utc(row.updated_at) or datetime.now(UTC),
    )


class AgentWorkflowService:
    """Entry point managing checkpointed LangGraph start, inspect, stream, and resume."""

    def __init__(
        self,
        *,
        deps: WorkflowDependencies,
        approval_service: ApprovalService,
        checkpointer_manager: WorkflowCheckpointerManager | None = None,
    ) -> None:
        self._deps = deps
        self._approvals = approval_service
        self._checkpointer_mgr = checkpointer_manager or WorkflowCheckpointerManager(
            database_url=deps.settings.database_url,
            is_test_env=(deps.settings.app_env == "test"),
        )
        self._graph: (
            CompiledStateGraph[AgentWorkflowState, None, AgentWorkflowState, AgentWorkflowState]
            | None
        ) = None

    @property
    def checkpointer_backend(self) -> str:
        if self._graph is None:
            self._get_graph()
        return self._checkpointer_mgr.backend_kind

    def _ensure_ready(self) -> None:
        health = self._deps.db_manager.check_health()
        if health.status != "reachable" or not health.workflows_schema_ready:
            raise DatabaseUnavailableError(health.detail)

    def _get_graph(
        self,
    ) -> CompiledStateGraph[AgentWorkflowState, None, AgentWorkflowState, AgentWorkflowState]:
        if self._graph is None:
            saver = self._checkpointer_mgr.get_saver()
            self._graph = build_atlas_workflow_graph(deps=self._deps, checkpointer=saver)
        return self._graph

    def _mark_run_failed(self, *, run_id: UUID, error_code: str, detail: str) -> AgentRunRecord:
        now = datetime.now(UTC)
        with self._deps.db_manager.session_scope() as session:
            row = session.get(AgentRun, run_id)
            if row is None:
                raise AtlasAPIError(
                    code="workflow_run_not_found",
                    message=f"Workflow run '{run_id}' was not found.",
                    status_code=status.HTTP_404_NOT_FOUND,
                )
            events = list(row.workflow_events or [])
            events.append(
                {
                    "event_type": "workflow_failed",
                    "node": "workflow_guard",
                    "detail": detail,
                    "timestamp": now.isoformat(),
                }
            )
            row.status = "failed"
            row.error_code = error_code
            row.final_response = detail
            row.workflow_events = events
            row.completed_at = now
            row.updated_at = now
            return _to_run_record(row)

    def _init_run_record(
        self,
        *,
        request_id: str,
        user_request: str,
        conversation_id: UUID | None,
        delegated_agents: list[str] | None = None,
    ) -> tuple[AgentRunRecord, AgentWorkflowState]:
        run_id = uuid4()
        graph_thread_id = f"thread-{run_id}"
        now = datetime.now(UTC)

        with self._deps.db_manager.session_scope() as session:
            if conversation_id is not None:
                conv = session.get(Conversation, conversation_id)
                if conv is None:
                    raise AtlasAPIError(
                        code="conversation_not_found",
                        message=f"Conversation '{conversation_id}' was not found.",
                        status_code=status.HTTP_404_NOT_FOUND,
                    )
                if conv.graph_thread_id:
                    graph_thread_id = conv.graph_thread_id
                else:
                    conv.graph_thread_id = graph_thread_id
                # Ensure run_id does not collide if reusing conversation thread cleanly
                existing_run = session.scalar(
                    select(AgentRun).where(AgentRun.graph_thread_id == graph_thread_id)
                )
                if existing_run is not None:
                    graph_thread_id = f"thread-{run_id}"

            row = AgentRun(
                id=run_id,
                request_id=request_id,
                conversation_id=conversation_id,
                graph_thread_id=graph_thread_id,
                user_request=user_request,
                status="running",
                plan_summary=[],
                delegated_agents=list(delegated_agents or []),
                agent_outputs=[],
                disagreements=[],
                workflow_events=[
                    {
                        "event_type": "workflow_started",
                        "node": "start",
                        "detail": "Started LangGraph workflow.",
                        "timestamp": now.isoformat(),
                    }
                ],
                step_count=0,
                started_at=now,
                updated_at=now,
            )
            session.add(row)
            session.flush()
            record = _to_run_record(row)

        initial_state: AgentWorkflowState = {
            "request_id": request_id,
            "run_id": str(run_id),
            "conversation_id": str(conversation_id) if conversation_id else None,
            "graph_thread_id": graph_thread_id,
            "user_request": user_request,
            "delegated_agents": list(delegated_agents or []),
            "delegated_agent_index": 0,
            "delegation_depth": 1,
            "step_count": 0,
            "max_steps": self._deps.settings.workflow_max_steps,
            "workflow_started_monotonic": time.perf_counter(),
            "tool_calls_completed": [],
            "agent_outputs": [],
            "disagreements": [],
            "evidence_refs": [],
            "events_log": list(record.workflow_events),
        }
        return record, initial_state

    async def start_run(
        self,
        *,
        request_id: str,
        user_request: str,
        conversation_id: UUID | None = None,
        delegated_agents: list[str] | None = None,
    ) -> AgentRunRecord:
        """Start a workflow synchronously to completion or approval interrupt."""
        self._ensure_ready()
        record, initial_state = self._init_run_record(
            request_id=request_id,
            user_request=user_request,
            conversation_id=conversation_id,
            delegated_agents=delegated_agents,
        )
        compiled = self._get_graph()
        config: dict[str, Any] = {
            "configurable": {"thread_id": record.graph_thread_id},
            "recursion_limit": self._deps.settings.workflow_recursion_limit,
        }

        try:
            await asyncio.wait_for(
                compiled.ainvoke(initial_state, config=config),  # type: ignore[arg-type]
                timeout=self._deps.settings.workflow_timeout_seconds,
            )
        except TimeoutError:
            return self._mark_run_failed(
                run_id=record.id,
                error_code="workflow_timeout",
                detail="Workflow exceeded configured runtime timeout.",
            )
        except GraphRecursionError:
            return self._mark_run_failed(
                run_id=record.id,
                error_code="workflow_recursion_limit",
                detail="Workflow halted cleanly after hitting recursion limit.",
            )
        except Exception as exc:
            return self._mark_run_failed(
                run_id=record.id,
                error_code="workflow_execution_error",
                detail=f"Workflow failed recoverably: {type(exc).__name__}",
            )

        return self.get_run(record.id)

    async def resume_run(
        self,
        *,
        run_id: UUID,
        decision: str,
        note: str | None = None,
    ) -> AgentRunRecord:
        """Apply user approval decision to DB and resume paused LangGraph thread."""
        self._ensure_ready()
        run = self.get_run(run_id)
        if run.status != "paused_approval" or run.pending_approval_id is None:
            raise AtlasAPIError(
                code="workflow_not_paused",
                message=f"Workflow run '{run_id}' is '{run.status}', not waiting for approval.",
                status_code=status.HTTP_409_CONFLICT,
            )

        if decision == "approved":
            self._approvals.approve(run.pending_approval_id, note=note)
        else:
            self._approvals.reject(run.pending_approval_id, note=note)

        compiled = self._get_graph()
        config: dict[str, Any] = {
            "configurable": {"thread_id": run.graph_thread_id},
            "recursion_limit": self._deps.settings.workflow_recursion_limit,
        }

        try:
            await asyncio.wait_for(
                compiled.ainvoke(
                    Command(resume={"decision": decision, "note": note}),
                    config=config,  # type: ignore[arg-type]
                ),
                timeout=self._deps.settings.workflow_timeout_seconds,
            )
        except TimeoutError:
            return self._mark_run_failed(
                run_id=run.id,
                error_code="workflow_timeout",
                detail="Resumed workflow exceeded configured runtime timeout.",
            )
        except GraphRecursionError:
            return self._mark_run_failed(
                run_id=run.id,
                error_code="workflow_recursion_limit",
                detail="Resumed workflow halted cleanly after hitting recursion limit.",
            )
        except Exception as exc:
            return self._mark_run_failed(
                run_id=run.id,
                error_code="workflow_resume_error",
                detail=f"Workflow resume failed cleanly: {type(exc).__name__}",
            )

        return self.get_run(run.id)

    async def stream_events(
        self,
        *,
        request_id: str,
        user_request: str,
        conversation_id: UUID | None = None,
        delegated_agents: list[str] | None = None,
    ) -> AsyncIterator[str]:
        """Execute workflow while streaming normalized SSE events for the React Activity UI."""
        self._ensure_ready()
        record, initial_state = self._init_run_record(
            request_id=request_id,
            user_request=user_request,
            conversation_id=conversation_id,
            delegated_agents=delegated_agents,
        )
        compiled = self._get_graph()
        config: dict[str, Any] = {
            "configurable": {"thread_id": record.graph_thread_id},
            "recursion_limit": self._deps.settings.workflow_recursion_limit,
        }

        yield format_sse_event(
            "workflow_started",
            {"run_id": str(record.id), "graph_thread_id": record.graph_thread_id},
        )

        emitted_count = len(record.workflow_events)
        try:
            async for chunk in compiled.astream(
                initial_state,
                config=config,  # type: ignore[arg-type]
                stream_mode="updates",
            ):
                if isinstance(chunk, dict):
                    if "__interrupt__" in chunk:
                        updated = self.get_run(record.id)
                        yield format_sse_event(
                            "approval_required",
                            {
                                "run_id": str(updated.id),
                                "approval_id": (
                                    str(updated.pending_approval_id)
                                    if updated.pending_approval_id
                                    else None
                                ),
                            },
                        )
                        yield format_sse_event(
                            "workflow_paused",
                            {"run_id": str(updated.id), "status": updated.status},
                        )
                        return

                    for node_name, patch in chunk.items():
                        if isinstance(patch, dict):
                            logs = patch.get("events_log")
                            if isinstance(logs, list) and len(logs) > emitted_count:
                                for ev in logs[emitted_count:]:
                                    ev_type = str(ev.get("event_type", "node_transition"))
                                    if ev_type in (
                                        "agent_started",
                                        "agent_completed",
                                        "tool_started",
                                        "tool_completed",
                                    ):
                                        yield format_sse_event(
                                            ev_type,
                                            {
                                                "run_id": str(record.id),
                                                "node": node_name,
                                                "detail": ev.get("detail", ""),
                                            },
                                        )
                                emitted_count = len(logs)

            final_run = self.get_run(record.id)
            if final_run.final_response:
                yield format_sse_event(
                    "assistant_token",
                    {"run_id": str(final_run.id), "text": final_run.final_response},
                )
            yield format_sse_event(
                "workflow_completed",
                {"run_id": str(final_run.id), "status": final_run.status},
            )
        except Exception as exc:
            failed = self._mark_run_failed(
                run_id=record.id,
                error_code="workflow_stream_error",
                detail=f"Workflow failed safely: {type(exc).__name__}",
            )
            yield format_sse_event(
                "workflow_failed",
                {"run_id": str(failed.id), "error_code": failed.error_code},
            )

    def list_runs(self, *, limit: int = 25, offset: int = 0) -> AgentRunListResponse:
        self._ensure_ready()
        with self._deps.db_manager.session_scope() as session:
            total = int(session.scalar(select(func.count(AgentRun.id))) or 0)
            rows = list(
                session.scalars(
                    select(AgentRun)
                    .order_by(AgentRun.started_at.desc())
                    .limit(limit)
                    .offset(offset)
                ).all()
            )
            items = [_to_run_record(r) for r in rows]
            return AgentRunListResponse(
                items=items,
                total=total,
                limit=limit,
                offset=offset,
                has_more=(offset + len(items)) < total,
            )

    def get_run(self, run_id: UUID) -> AgentRunRecord:
        self._ensure_ready()
        with self._deps.db_manager.session_scope() as session:
            row = session.get(AgentRun, run_id)
            if row is None:
                raise AtlasAPIError(
                    code="workflow_run_not_found",
                    message=f"Workflow run '{run_id}' was not found.",
                    status_code=status.HTTP_404_NOT_FOUND,
                )
            return _to_run_record(row)

    def dispose(self) -> None:
        self._checkpointer_mgr.dispose()
        self._graph = None
