"""Intake, structured classification, bounded context loading, and planning nodes."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

from app.core.errors import AtlasAPIError
from app.schemas.chat import ChatRequest
from app.workflows.nodes import WorkflowDependencies
from app.workflows.state import (
    AgentWorkflowState,
    StructuredRouteDecision,
    WorkflowIntent,
)


def _append_event(
    state: AgentWorkflowState,
    *,
    event_type: str,
    node: str,
    detail: str,
) -> list[dict[str, Any]]:
    logs = list(state.get("events_log") or [])[-30:]
    logs.append(
        {
            "event_type": event_type,
            "node": node,
            "detail": detail,
            "timestamp": datetime.now(UTC).isoformat(),
        }
    )
    return logs


def _deterministic_classify(
    *,
    user_request: str,
    registered_names: set[str],
) -> StructuredRouteDecision:
    low = user_request.lower()

    if "echo" in low and "harness_echo_test" in registered_names:
        return StructuredRouteDecision(
            intent="workspace_read",
            selected_agent="workspace_reader",
            plan_steps=["Call harness_echo_test read-only tool", "Compose final answer"],
            tool_name="harness_echo_test",
            tool_arguments={"message": user_request[:280]},
        )

    if (
        any(kw in low for kw in ("overview", "counts", "how many projects", "workspace status"))
        and "get_workspace_overview" in registered_names
    ):
        return StructuredRouteDecision(
            intent="workspace_read",
            selected_agent="workspace_reader",
            plan_steps=["Inspect local workspace counts via harness", "Summarize results"],
            tool_name="get_workspace_overview",
            tool_arguments={"include_documents": True},
        )

    if any(kw in low for kw in ("document", "pdf", "docx", "uploaded", "cite", "research")):
        return StructuredRouteDecision(
            intent="document_qa",
            selected_agent="research",
            plan_steps=[
                "Load structured context and matching document passages",
                "Compose response",
            ],
        )

    if any(kw in low for kw in ("send email", "external", "delete ", "write note")):
        return StructuredRouteDecision(
            intent="action_request",
            selected_agent="action_runner",
            plan_steps=["Identify requested action", "Route through approval policy"],
        )

    return StructuredRouteDecision(
        intent="chat",
        selected_agent="assistant",
        plan_steps=["Load relevant workspace context", "Compose local response"],
    )


async def load_conversation_node(
    state: AgentWorkflowState, deps: WorkflowDependencies
) -> dict[str, Any]:
    """Load bounded recent conversation turns when conversation_id is attached."""
    steps = int(state.get("step_count", 0)) + 1
    conv_id = state.get("conversation_id")
    prior_messages: list[dict[str, str]] = []

    if conv_id:
        try:
            detail = deps.conversation_service.get_conversation_detail(
                conversation_id=conv_id,
                limit=8,
                offset=0,
            )
            prior_messages = [
                {"role": m.role, "content": m.content[:600]}
                for m in detail.messages[-8:]
                if m.status == "completed"
            ]
        except AtlasAPIError:
            prior_messages = []

    return {
        "messages": prior_messages,
        "step_count": steps,
        "events_log": _append_event(
            state,
            event_type="node_transition",
            node="load_conversation",
            detail=f"Loaded {len(prior_messages)} prior turn(s).",
        ),
    }


async def classify_request_node(
    state: AgentWorkflowState, deps: WorkflowDependencies
) -> dict[str, Any]:
    """Use validated structured model classification with deterministic safe fallback."""
    steps = int(state.get("step_count", 0)) + 1
    user_req = state.get("user_request", "")
    registered_tools = deps.tool_registry.list_public()
    registered_names = {t.name for t in registered_tools}

    decision: StructuredRouteDecision | None = None
    tool_desc = ", ".join(f"{t.name} ({t.permission_class})" for t in registered_tools) or "none"
    classifier_prompt = (
        "Classify the user request into a compact JSON object with keys: "
        '"intent" ("chat" | "workspace_read" | "document_qa" | "action_request"), '
        '"selected_agent" ("assistant" | "workspace_reader" | "research" | "action_runner"), '
        '"plan_steps" (up to 4 short strings), '
        '"tool_name" (one of [' + tool_desc + "] or null), "
        '"tool_arguments" (JSON object). Return ONLY raw JSON.'
    )

    try:
        model_resp = await deps.model_service.generate(
            request_id=state["request_id"],
            payload=ChatRequest(
                content=user_req[:1200],
                stream=False,
                options={"max_tokens": 220, "temperature": 0.0},
            ),
            system_prompt_override=classifier_prompt,
        )
        raw_text = model_resp.content.strip()
        start = raw_text.find("{")
        end = raw_text.rfind("}")
        if start != -1 and end > start:
            parsed_json = json.loads(raw_text[start : end + 1])
            candidate = StructuredRouteDecision.model_validate(parsed_json)
            if candidate.tool_name and candidate.tool_name not in registered_names:
                candidate.tool_name = None
            decision = candidate
    except Exception:
        decision = None

    # Enforce deterministic keyword safeguards when model omits tools or is unavailable.
    deterministic = _deterministic_classify(
        user_request=user_req,
        registered_names=registered_names,
    )
    if decision is None:
        decision = deterministic
    elif decision.tool_name is None and deterministic.tool_name is not None:
        decision.tool_name = deterministic.tool_name
        decision.tool_arguments = deterministic.tool_arguments
        decision.intent = deterministic.intent
        decision.selected_agent = deterministic.selected_agent
        if not decision.plan_steps:
            decision.plan_steps = deterministic.plan_steps

    intent_val: WorkflowIntent = decision.intent
    return {
        "intent": intent_val,
        "selected_agent": decision.selected_agent,
        "plan": decision.plan_steps or deterministic.plan_steps,
        "requested_tool_name": decision.tool_name,
        "requested_tool_args": decision.tool_arguments,
        "step_count": steps,
        "events_log": _append_event(
            state,
            event_type="node_transition",
            node="classify_request",
            detail=f"Classified as '{intent_val}' (tool={decision.tool_name or 'none'}).",
        ),
    }


async def load_context_node(
    state: AgentWorkflowState, deps: WorkflowDependencies
) -> dict[str, Any]:
    """Load bounded structured context and optional document passage summaries."""
    steps = int(state.get("step_count", 0)) + 1
    user_req = state.get("user_request", "")
    summary: dict[str, Any] = {
        "entities": [],
        "warnings": [],
        "document_matches": [],
    }

    health = deps.db_manager.check_health()
    if health.status == "reachable" and health.context_schema_ready:
        try:
            pkg = deps.context_service.build_context_for_query(query=user_req[:200], limit=5)
            summary["entities"] = [
                {
                    "type": e.entity_type,
                    "title": e.title,
                    "status": e.status,
                    "review_status": e.review_status,
                }
                for e in pkg.entities[:5]
            ]
            summary["warnings"] = [w.message for w in pkg.warnings[:4]]
        except Exception:
            pass

    if state.get("intent") == "document_qa" and health.documents_schema_ready:
        try:
            docs = await deps.retrieval_service.search(query=user_req[:300], limit=3)
            summary["document_matches"] = [
                {
                    "label": m.citation_label,
                    "title": m.document_title,
                    "location": m.source_location,
                    "excerpt": m.excerpt[:260],
                }
                for m in docs.matches[:3]
            ]
        except Exception:
            pass

    return {
        "context_summary": summary,
        "step_count": steps,
        "events_log": _append_event(
            state,
            event_type="node_transition",
            node="load_context",
            detail=(
                f"Context loaded ({len(summary['entities'])} entities, "
                f"{len(summary['document_matches'])} doc matches)."
            ),
        ),
    }


async def plan_node(
    state: AgentWorkflowState, deps: WorkflowDependencies
) -> dict[str, Any]:
    """Finalize bounded plan steps and check run step ceiling before routing."""
    steps = int(state.get("step_count", 0)) + 1
    max_steps = int(state.get("max_steps", deps.settings.workflow_max_steps))
    if steps >= max_steps:
        return {
            "step_count": steps,
            "error_code": "workflow_max_steps_exceeded",
            "status": "failed",
            "events_log": _append_event(
                state,
                event_type="workflow_failed",
                node="plan",
                detail="Workflow exceeded maximum step limit.",
            ),
        }

    plan_steps = list(state.get("plan") or ["Prepare response"])
    tool_name = state.get("requested_tool_name")
    return {
        "plan": plan_steps[:6],
        "step_count": steps,
        "events_log": _append_event(
            state,
            event_type="node_transition",
            node="plan",
            detail=f"Plan ready with {len(plan_steps)} step(s) (tool={tool_name or 'none'}).",
        ),
    }
