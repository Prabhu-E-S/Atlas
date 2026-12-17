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


def _deterministic_multi_agent_summary(
    *,
    agent_outputs: list[dict[str, Any]],
    disagreements: list[dict[str, Any]],
    evidence_refs: list[str],
) -> str:
    """Compose factual multi-agent answer preserving evidence refs and unresolved conflicts."""
    lines: list[str] = []
    for out in agent_outputs:
        agent_name = out.get("agent_name", "agent")
        lines.append(f"[{agent_name}] {out.get('summary', '')}")
        for f in (out.get("findings") or [])[:4]:
            refs = f.get("evidence_refs") or []
            ref_str = f" [refs: {', '.join(refs)}]" if refs else f" [{f.get('basis', 'inference')}]"
            lines.append(f"- {f.get('claim')}{ref_str}")
        for u in (out.get("uncertainties") or [])[:2]:
            lines.append(f"  Uncertainty: {u}")

    if disagreements:
        lines.append("")
        lines.append("UNRESOLVED DISAGREEMENTS (not averaged):")
        for d in disagreements:
            lines.append(f"- {d.get('topic')}: {d.get('summary')}")
            for pos in d.get("positions") or []:
                refs = ", ".join(pos.get("evidence_refs") or []) or "no refs"
                lines.append(
                    f"  * {pos.get('agent_name')}: {pos.get('claim')} [evidence: {refs}]"
                )

    if evidence_refs:
        lines.append("")
        lines.append(f"Cited evidence refs: {', '.join(evidence_refs[:12])}")

    return "\n".join(lines).strip()


async def compose_response_node(
    state: AgentWorkflowState, deps: WorkflowDependencies
) -> dict[str, Any]:
    """Compose final bounded response using agent results, conflicts, and tools."""
    steps = int(state.get("step_count", 0)) + 1
    user_req = state.get("user_request", "")
    tool_results = list(state.get("tool_calls_completed") or [])
    context_summary = dict(state.get("context_summary") or {})
    agent_outputs = list(state.get("agent_outputs") or [])
    disagreements = list(state.get("disagreements") or [])
    evidence_refs = list(state.get("evidence_refs") or [])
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
        {
            "context": context_summary,
            "tools": tool_results,
            "agent_outputs": agent_outputs,
            "disagreements": disagreements,
            "evidence_refs": evidence_refs,
        },
        default=str,
    )
    conflict_rule = (
        "CRITICAL: One or more UNRESOLVED DISAGREEMENTS exist in the payload. "
        "Present BOTH positions with their exact evidence references and keep them unresolved; "
        "NEVER average away or pick one unsupported winner.\n"
        if disagreements
        else ""
    )
    system_ctx = (
        "You are ATLAS composing a final workflow response. "
        "Summarize cleanly using ONLY the supplied workflow_results JSON. "
        "Cite exact evidence references from findings and distinguish facts from inferences. "
        f"{conflict_rule}"
        "Never invent tool outputs or actions.\n"
        f"<workflow_results>\n{payload_json[:10000]}\n</workflow_results>"
    )

    try:
        model_resp = await deps.model_service.generate(
            request_id=state["request_id"],
            payload=ChatRequest(
                content=user_req[:1500],
                stream=False,
                options={"max_tokens": 260, "temperature": 0.1},
            ),
            system_prompt_override=system_ctx,
        )
        final_text = model_resp.content.strip()
        # Keep unresolved conflicts visible even if a small local model omits details.
        if (
            disagreements
            and "disagreement" not in final_text.lower()
            and "conflict" not in final_text.lower()
        ):
            conflict_lines = [f"- {d.get('summary')}" for d in disagreements]
            final_text = (
                f"{final_text}\n\nUnresolved Disagreements:\n" + "\n".join(conflict_lines)
            )
    except AtlasAPIError:
        if agent_outputs:
            final_text = _deterministic_multi_agent_summary(
                agent_outputs=agent_outputs,
                disagreements=disagreements,
                evidence_refs=evidence_refs,
            )
        elif tool_results:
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
            row.delegated_agents = list(state.get("delegated_agents") or [])
            row.agent_outputs = list(state.get("agent_outputs") or [])
            row.disagreements = list(state.get("disagreements") or [])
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
