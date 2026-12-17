"""Response composition, recoverable failure, and DB persistence nodes."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import select

from app.core.errors import AtlasAPIError
from app.database.models.runtime import AgentRun
from app.schemas.chat import ChatRequest
from app.workflows.nodes import WorkflowDependencies
from app.workflows.nodes.intake import _append_event
from app.workflows.state import AgentWorkflowState


async def compose_response_node(
    state: AgentWorkflowState, deps: WorkflowDependencies
) -> dict[str, Any]:
    """Compose final bounded response using context and harness tool results."""
    steps = int(state.get("step_count", 0)) + 1
    user_req = state.get("user_request", "")
    tool_results = list(state.get("tool_calls_completed") or [])
    context_summary = dict(state.get("context_summary") or {})
    approval_decision = state.get("approval_decision")

    if approval_decision == "rejected":
        denied_code = state.get("error_code")
        msg = (
            f"Action blocked by harness policy ({denied_code})."
            if denied_code
            else "Requested action was rejected by the user and was not executed."
        )
        return {
            "final_response": msg,
            "status": "rejected",
            "step_count": steps,
            "events_log": _append_event(
                state,
                event_type="workflow_completed",
                node="compose_response",
                detail=msg,
            ),
        }

    payload_json = json.dumps(
        {"context": context_summary, "tools": tool_results},
        default=str,
    )
    system_ctx = (
        "You are ATLAS composing a final workflow response. "
        "Summarize cleanly using ONLY the supplied tool_results and context_summary JSON. "
        "Never invent tool outputs or actions.\n"
        f"<workflow_results>\n{payload_json}\n</workflow_results>"
    )

    try:
        model_resp = await deps.model_service.generate(
            request_id=state["request_id"],
            payload=ChatRequest(content=user_req[:1500], stream=False),
            system_prompt_override=system_ctx,
        )
        final_text = model_resp.content.strip()
    except AtlasAPIError:
        if tool_results:
            last = tool_results[-1]
            final_text = (
                f"Executed {last.get('tool_name')} ({last.get('status')}): "
                f"{json.dumps(last.get('data', {}), default=str)}"
            )
        else:
            entity_count = len(context_summary.get("entities", []))
            final_text = f"Workflow processed locally (entities: {entity_count})."

    return {
        "final_response": final_text,
        "status": "completed",
        "step_count": steps,
        "events_log": _append_event(
            state,
            event_type="workflow_completed",
            node="compose_response",
            detail="Composed final workflow response.",
        ),
    }


async def handle_failure_node(
    state: AgentWorkflowState, deps: WorkflowDependencies
) -> dict[str, Any]:
    """Recover gracefully when step caps, timeouts, or routing failures occur."""
    del deps
    steps = int(state.get("step_count", 0)) + 1
    code = state.get("error_code") or "workflow_failed"
    final_msg = f"Workflow stopped safely ({code}). Inspect audit logs for details."
    return {
        "final_response": final_msg,
        "status": "failed",
        "error_code": code,
        "step_count": steps,
        "events_log": _append_event(
            state,
            event_type="workflow_failed",
            node="handle_failure",
            detail=final_msg,
        ),
    }


async def persist_result_node(
    state: AgentWorkflowState, deps: WorkflowDependencies
) -> dict[str, Any]:
    """Update canonical AgentRun row in PostgreSQL and optional Conversation assistant turn."""
    steps = int(state.get("step_count", 0)) + 1
    now = datetime.now(UTC)
    final_status = state.get("status") or "completed"
    if final_status not in ("running", "paused_approval", "completed", "failed", "rejected"):
        final_status = "completed"

    pending_id: UUID | None = None
    if state.get("pending_approval_id"):
        try:
            pending_id = UUID(str(state["pending_approval_id"]))
        except ValueError:
            pending_id = None

    events = _append_event(
        state,
        event_type="node_transition",
        node="persist_result",
        detail=f"Persisted workflow run with status '{final_status}'.",
    )

    with deps.db_manager.session_scope() as session:
        row = session.scalar(
            select(AgentRun).where(AgentRun.graph_thread_id == state["graph_thread_id"])
        )
        if row is not None:
            row.intent = state.get("intent")
            row.selected_agent = state.get("selected_agent")
            row.status = final_status
            row.pending_approval_id = pending_id
            row.plan_summary = list(state.get("plan") or [])
            row.workflow_events = events
            row.final_response = state.get("final_response")
            row.error_code = state.get("error_code")
            row.step_count = steps
            if final_status in ("completed", "failed", "rejected"):
                row.completed_at = now
            row.updated_at = now

    conv_id = state.get("conversation_id")
    final_text = (state.get("final_response") or "").strip()
    if conv_id and final_text and final_status in ("completed", "rejected"):
        try:
            deps.conversation_service.record_assistant_turn(
                conversation_id=conv_id,
                content=final_text,
                status="completed",
                metadata={"graph_thread_id": state["graph_thread_id"]},
            )
        except Exception:
            pass

    return {
        "step_count": steps,
        "status": final_status,
        "events_log": events,
    }
