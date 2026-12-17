"""Harness-bound execution, approval interrupt/resume, and idempotency nodes."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from langgraph.types import interrupt
from sqlalchemy import select

from app.database.models.runtime import AgentRun
from app.harness.approval_service import compute_payload_hash
from app.harness.definitions import ToolExecutionContext
from app.workflows.nodes import WorkflowDependencies
from app.workflows.nodes.intake import _append_event
from app.workflows.state import AgentWorkflowState


def _record_pause_in_db(
    *,
    deps: WorkflowDependencies,
    graph_thread_id: str,
    approval_id: str,
    events_log: list[dict[str, Any]],
    step_count: int,
) -> None:
    """Persist paused status and pending_approval_id cleanly before interrupting graph."""
    try:
        parsed_appr = UUID(approval_id)
    except ValueError:
        return
    with deps.db_manager.session_scope() as session:
        row = session.scalar(
            select(AgentRun).where(AgentRun.graph_thread_id == graph_thread_id)
        )
        if row is not None:
            row.status = "paused_approval"
            row.pending_approval_id = parsed_appr
            row.workflow_events = events_log
            row.step_count = step_count
            row.updated_at = datetime.now(UTC)


async def run_read_tool_node(
    state: AgentWorkflowState, deps: WorkflowDependencies
) -> dict[str, Any]:
    """Execute a read-only allow-listed tool cleanly through ToolExecutionService."""
    steps = int(state.get("step_count", 0)) + 1
    tool_name = str(state.get("requested_tool_name") or "")
    tool_args = dict(state.get("requested_tool_args") or {})

    ctx = ToolExecutionContext(
        request_id=state["request_id"],
        run_id=state["run_id"],
        graph_thread_id=state["graph_thread_id"],
        actor="assistant",
        origin_untrusted=True,
    )
    events = _append_event(
        state,
        event_type="tool_started",
        node="run_read_tool",
        detail=f"Invoking read-only tool '{tool_name}' via harness.",
    )

    result = await deps.tool_executor.execute(
        tool_name=tool_name,
        raw_args=tool_args,
        context=ctx,
    )
    completed = list(state.get("tool_calls_completed") or [])
    completed.append(
        {
            "execution_id": str(result.execution_id),
            "tool_name": tool_name,
            "status": result.status,
            "error_code": result.error_code,
            "data": result.data,
            "source_refs": result.source_refs,
            "payload_hash": result.payload_hash,
            "truncated": result.truncated,
        }
    )

    events = _append_event(
        {**state, "events_log": events},
        event_type="tool_completed",
        node="run_read_tool",
        detail=f"Tool '{tool_name}' finished with status '{result.status}'.",
    )

    return {
        "tool_calls_completed": completed,
        "step_count": steps,
        "error_code": result.error_code if result.status in ("denied", "error") else None,
        "events_log": events,
    }


async def prepare_approval_node(
    state: AgentWorkflowState, deps: WorkflowDependencies
) -> dict[str, Any]:
    """Run harness policy check once and persist pending approval before LangGraph interrupt."""
    steps = int(state.get("step_count", 0)) + 1
    tool_name = str(state.get("requested_tool_name") or "")
    tool_args = dict(state.get("requested_tool_args") or {})
    expected_hash = compute_payload_hash(tool_name, tool_args)

    prior_done = any(
        item.get("payload_hash") == expected_hash and item.get("status") == "success"
        for item in (state.get("tool_calls_completed") or [])
    )
    if prior_done:
        return {
            "approval_decision": "approved",
            "pending_approval_id": None,
            "step_count": steps,
            "events_log": _append_event(
                state,
                event_type="node_transition",
                node="prepare_approval",
                detail=f"Action '{tool_name}' already completed for this payload.",
            ),
        }

    ctx = ToolExecutionContext(
        request_id=state["request_id"],
        run_id=state["run_id"],
        graph_thread_id=state["graph_thread_id"],
        actor="assistant",
        origin_untrusted=True,
        reason=state.get("user_request", "")[:240],
    )
    gate_result = await deps.tool_executor.execute(
        tool_name=tool_name,
        raw_args=tool_args,
        context=ctx,
    )

    if gate_result.status == "denied":
        completed = list(state.get("tool_calls_completed") or [])
        completed.append(
            {
                "execution_id": str(gate_result.execution_id),
                "tool_name": tool_name,
                "status": "denied",
                "error_code": gate_result.error_code,
                "data": gate_result.data,
                "payload_hash": gate_result.payload_hash,
            }
        )
        return {
            "tool_calls_completed": completed,
            "error_code": gate_result.error_code,
            "approval_decision": "rejected",
            "pending_approval_id": None,
            "step_count": steps,
            "events_log": _append_event(
                state,
                event_type="tool_completed",
                node="prepare_approval",
                detail=f"Harness denied '{tool_name}' ({gate_result.error_code}).",
            ),
        }

    if gate_result.status == "approval_required" and gate_result.approval_id is not None:
        appr_id_str = str(gate_result.approval_id)
        paused_events = _append_event(
            state,
            event_type="approval_required",
            node="prepare_approval",
            detail=f"Approval '{appr_id_str}' required for '{tool_name}'.",
        )
        paused_events = _append_event(
            {**state, "events_log": paused_events},
            event_type="workflow_paused",
            node="prepare_approval",
            detail="Workflow paused at human approval gate.",
        )
        _record_pause_in_db(
            deps=deps,
            graph_thread_id=state["graph_thread_id"],
            approval_id=appr_id_str,
            events_log=paused_events,
            step_count=steps,
        )
        return {
            "pending_approval_id": appr_id_str,
            "approval_decision": None,
            "status": "paused_approval",
            "step_count": steps,
            "events_log": paused_events,
        }

    completed = list(state.get("tool_calls_completed") or [])
    completed.append(
        {
            "execution_id": str(gate_result.execution_id),
            "tool_name": tool_name,
            "status": gate_result.status,
            "data": gate_result.data,
            "payload_hash": gate_result.payload_hash,
        }
    )
    return {
        "tool_calls_completed": completed,
        "approval_decision": "approved",
        "pending_approval_id": None,
        "step_count": steps,
    }


async def wait_for_approval_node(
    state: AgentWorkflowState, deps: WorkflowDependencies
) -> dict[str, Any]:
    """Pure side-effect-free LangGraph interrupt node awaiting Command(resume=...)."""
    del deps
    steps = int(state.get("step_count", 0)) + 1
    appr_id = state.get("pending_approval_id")
    tool_name = str(state.get("requested_tool_name") or "")

    resume_val = interrupt(
        {
            "approval_id": appr_id,
            "tool_name": tool_name,
        }
    )

    decision = "rejected"
    note: str | None = None
    if isinstance(resume_val, dict):
        raw_dec = str(resume_val.get("decision", "rejected")).lower()
        decision = "approved" if raw_dec == "approved" else "rejected"
        raw_note = resume_val.get("note")
        note = str(raw_note) if raw_note is not None else None
    elif resume_val is True or str(resume_val).lower() == "approved":
        decision = "approved"

    return {
        "approval_decision": decision,
        "approval_note": note,
        "status": "rejected" if decision == "rejected" else "running",
        "step_count": steps,
        "events_log": _append_event(
            state,
            event_type="node_transition",
            node="wait_for_approval",
            detail=f"Resumed workflow with user decision '{decision}'.",
        ),
    }


async def execute_approved_action_node(
    state: AgentWorkflowState, deps: WorkflowDependencies
) -> dict[str, Any]:
    """Execute the previously approved action via harness without duplicating prior runs."""
    steps = int(state.get("step_count", 0)) + 1
    tool_name = str(state.get("requested_tool_name") or "")
    tool_args = dict(state.get("requested_tool_args") or {})
    expected_hash = compute_payload_hash(tool_name, tool_args)

    completed = list(state.get("tool_calls_completed") or [])
    if any(
        item.get("payload_hash") == expected_hash and item.get("status") == "success"
        for item in completed
    ):
        return {
            "step_count": steps,
            "events_log": _append_event(
                state,
                event_type="node_transition",
                node="execute_approved_action",
                detail=f"Skipped already-executed approved action '{tool_name}'.",
            ),
        }

    appr_raw = state.get("pending_approval_id")
    appr_uuid = UUID(appr_raw) if appr_raw else None
    ctx = ToolExecutionContext(
        request_id=state["request_id"],
        run_id=state["run_id"],
        graph_thread_id=state["graph_thread_id"],
        actor="user",
        origin_untrusted=False,
        approval_id=appr_uuid,
    )
    events = _append_event(
        state,
        event_type="tool_started",
        node="execute_approved_action",
        detail=f"Executing approved action '{tool_name}' via harness.",
    )
    result = await deps.tool_executor.execute(
        tool_name=tool_name,
        raw_args=tool_args,
        context=ctx,
    )
    completed.append(
        {
            "execution_id": str(result.execution_id),
            "tool_name": tool_name,
            "status": result.status,
            "error_code": result.error_code,
            "data": result.data,
            "payload_hash": result.payload_hash,
            "approval_id": str(result.approval_id) if result.approval_id else None,
        }
    )
    events = _append_event(
        {**state, "events_log": events},
        event_type="tool_completed",
        node="execute_approved_action",
        detail=f"Approved action '{tool_name}' finished with status '{result.status}'.",
    )

    return {
        "tool_calls_completed": completed,
        "error_code": result.error_code if result.status in ("denied", "error") else None,
        "step_count": steps,
        "events_log": events,
    }
