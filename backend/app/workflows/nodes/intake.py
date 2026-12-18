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

# Domain tools owned exclusively by Phase 09-10 specialized agents.
_SPECIALIST_TOOL_TO_AGENT: dict[str, str] = {
    "read_project_status": "project_agent",
    "list_repositories": "project_agent",
    "get_repository_activity": "project_agent",
    "list_open_issues": "project_agent",
    "get_pull_request_summary": "project_agent",
    "search_research_documents": "research_agent",
    "query_planning_schedule": "planning_agent",
    "list_calendar_events": "planning_agent",
    "find_schedule_windows": "planning_agent",
    "read_communication_records": "communication_agent",
    "search_email_metadata": "communication_agent",
    "get_email_message_detail": "communication_agent",
}
_UTILITY_READ_TOOLS = frozenset({"harness_echo_test", "get_workspace_overview"})


def _append_event(
    state: AgentWorkflowState,
    *,
    event_type: str,
    node: str,
    detail: str,
) -> list[dict[str, Any]]:
    logs = list(state.get("events_log") or [])[-35:]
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
    deps: WorkflowDependencies,
) -> StructuredRouteDecision:
    from app.workflows.supervisor import plan_delegated_agents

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

    if any(kw in low for kw in ("send email", "external", "delete ", "write note")):
        return StructuredRouteDecision(
            intent="action_request",
            selected_agent="action_runner",
            plan_steps=["Identify requested action", "Route through approval policy"],
        )

    delegated = plan_delegated_agents(
        user_request=user_request,
        candidate_agents=None,
        requested_tool_name=None,
        agent_registry=deps.agent_registry,
        max_agents=deps.settings.workflow_max_delegated_agents,
    )
    if delegated:
        if len(delegated) > 1:
            return StructuredRouteDecision(
                intent="multi_agent_synthesis",
                selected_agent=f"supervisor({','.join(delegated)})"[:64],
                delegated_agents=delegated,
                plan_steps=[
                    f"Delegate sequentially to {', '.join(delegated)}",
                    "Aggregate evidence and surface disagreements",
                ],
            )
        solo = delegated[0]
        intent: WorkflowIntent = "document_qa" if solo == "research_agent" else "workspace_read"
        return StructuredRouteDecision(
            intent=intent,
            selected_agent=solo,
            delegated_agents=[solo],
            plan_steps=[
                f"Run specialized role '{solo}' through ATLAS harness",
                "Compose evidence-cited response",
            ],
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
    from app.workflows.supervisor import plan_delegated_agents

    steps = int(state.get("step_count", 0)) + 1
    user_req = state.get("user_request", "")
    registered_tools = deps.tool_registry.list_public()
    registered_names = {t.name for t in registered_tools}
    preset_delegates = list(state.get("delegated_agents") or [])

    decision: StructuredRouteDecision | None = None
    if not preset_delegates:
        direct_tools = [
            t for t in registered_tools if t.name not in _SPECIALIST_TOOL_TO_AGENT
        ]
        tool_desc = ", ".join(
            f"{t.name} ({t.permission_class})" for t in direct_tools
        ) or "none"
        agent_names = ", ".join(deps.agent_registry.names())
        classifier_prompt = (
            "Classify the user request into a compact JSON object with keys: "
            '"intent" ("chat" | "workspace_read" | "document_qa" | '
            '"action_request" | "multi_agent_synthesis"), '
            '"selected_agent" ("assistant" | "workspace_reader" | "action_runner" | '
            f"{agent_names}), "
            f'"delegated_agents" (subset of [{agent_names}] up to '
            f"{deps.settings.workflow_max_delegated_agents} items), "
            '"plan_steps" (up to 4 short strings), '
            '"tool_name" (ONLY from direct tools [' + tool_desc + "] or null when delegating), "
            '"tool_arguments" (JSON object). '
            "For GitHub/project, document, planning, or email questions, ALWAYS set "
            '"tool_name" to null and select the matching role(s) in "delegated_agents". '
            "Return ONLY raw JSON."
        )

        try:
            model_resp = await deps.model_service.generate(
                request_id=state["request_id"],
                payload=ChatRequest(
                    content=user_req[:1200],
                    stream=False,
                    options={"max_tokens": 240, "temperature": 0.0},
                ),
                system_prompt_override=classifier_prompt,
            )
            raw_text = model_resp.content.strip()
            start = raw_text.find("{")
            end = raw_text.rfind("}")
            if start != -1 and end > start:
                parsed_json = json.loads(raw_text[start : end + 1])
                candidate = StructuredRouteDecision.model_validate(parsed_json)
                if candidate.tool_name and candidate.tool_name in _SPECIALIST_TOOL_TO_AGENT:
                    mapped_agent = _SPECIALIST_TOOL_TO_AGENT[candidate.tool_name]
                    if mapped_agent not in candidate.delegated_agents:
                        candidate.delegated_agents.append(mapped_agent)
                    candidate.tool_name = None
                    candidate.tool_arguments = {}
                elif candidate.tool_name and candidate.tool_name not in registered_names:
                    candidate.tool_name = None
                decision = candidate
        except Exception:
            decision = None

    deterministic = _deterministic_classify(
        user_request=user_req,
        registered_names=registered_names,
        deps=deps,
    )
    if decision is None:
        decision = deterministic
    elif deterministic.delegated_agents and (
        decision.tool_name is None or decision.tool_name in _UTILITY_READ_TOOLS
    ):
        decision.tool_name = None
        decision.tool_arguments = {}
        for ag in deterministic.delegated_agents:
            if ag not in decision.delegated_agents:
                decision.delegated_agents.append(ag)
        decision.intent = deterministic.intent
        if not decision.plan_steps:
            decision.plan_steps = deterministic.plan_steps
    elif decision.tool_name is None and deterministic.tool_name is not None:
        decision.tool_name = deterministic.tool_name
        decision.tool_arguments = deterministic.tool_arguments
        decision.intent = deterministic.intent
        decision.selected_agent = deterministic.selected_agent
        if not decision.plan_steps:
            decision.plan_steps = deterministic.plan_steps

    # Sanitize utility read-only tool args when model invents extra keys.
    if decision.tool_name == "get_workspace_overview":
        decision.tool_arguments = {
            "include_documents": bool(decision.tool_arguments.get("include_documents", True))
        }
    elif decision.tool_name == "harness_echo_test":
        raw_msg = str(decision.tool_arguments.get("message") or user_req[:280]).strip()
        decision.tool_arguments = {"message": (raw_msg or "echo")[:300]}

    # Explicit request override (e.g. evaluation harness or API caller targeting specialists)
    if preset_delegates:
        valid_preset = [
            name for name in preset_delegates if deps.agent_registry.get(name) is not None
        ][: deps.settings.workflow_max_delegated_agents]
        delegated_agents = valid_preset
        decision.tool_name = None
        decision.intent = "multi_agent_synthesis" if len(valid_preset) > 1 else "workspace_read"
        decision.selected_agent = (
            f"supervisor({','.join(valid_preset)})"[:64]
            if len(valid_preset) > 1
            else (valid_preset[0] if valid_preset else "assistant")
        )
        decision.plan_steps = [
            f"Delegate sequentially to {', '.join(valid_preset)}",
            "Aggregate evidence and surface conflicts",
        ]
    else:
        delegated_agents = plan_delegated_agents(
            user_request=user_req,
            candidate_agents=decision.delegated_agents,
            requested_tool_name=decision.tool_name,
            agent_registry=deps.agent_registry,
            max_agents=deps.settings.workflow_max_delegated_agents,
        )
        if delegated_agents and decision.tool_name is None:
            decision.selected_agent = (
                f"supervisor({','.join(delegated_agents)})"[:64]
                if len(delegated_agents) > 1
                else delegated_agents[0]
            )
            if len(delegated_agents) > 1:
                decision.intent = "multi_agent_synthesis"

    intent_val: WorkflowIntent = decision.intent
    return {
        "intent": intent_val,
        "selected_agent": decision.selected_agent,
        "delegated_agents": delegated_agents,
        "delegated_agent_index": 0,
        "delegation_depth": int(state.get("delegation_depth", 1)),
        "plan": decision.plan_steps or deterministic.plan_steps,
        "requested_tool_name": decision.tool_name,
        "requested_tool_args": decision.tool_arguments,
        "step_count": steps,
        "events_log": _append_event(
            state,
            event_type="node_transition",
            node="classify_request",
            detail=(
                f"Classified as '{intent_val}' "
                f"(tool={decision.tool_name or 'none'}, "
                f"delegated={delegated_agents or ['none']})."
            ),
        ),
    }


async def load_context_node(
    state: AgentWorkflowState, deps: WorkflowDependencies
) -> dict[str, Any]:
    """Load bounded structured context for single-turn chat, keeping specialist scopes isolated."""
    steps = int(state.get("step_count", 0)) + 1
    delegated = list(state.get("delegated_agents") or [])
    user_req = state.get("user_request", "")
    summary: dict[str, Any] = {
        "entities": [],
        "warnings": [],
        "document_matches": [],
    }

    # Specialist agents assemble their own narrow role-scoped context in Phase 09.
    if not delegated:
        health = deps.db_manager.check_health()
        if health.status == "reachable" and health.context_schema_ready:
            try:
                pkg = deps.context_service.build_context_for_query(
                    query=user_req[:200], limit=5
                )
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
                "Delegated narrow context loading to specialized agent roles."
                if delegated
                else (
                    f"Context loaded ({len(summary['entities'])} entities, "
                    f"{len(summary['document_matches'])} doc matches)."
                )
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
    delegated = list(state.get("delegated_agents") or [])
    return {
        "plan": plan_steps[:6],
        "step_count": steps,
        "events_log": _append_event(
            state,
            event_type="node_transition",
            node="plan",
            detail=(
                f"Plan ready with {len(plan_steps)} step(s) "
                f"(tool={tool_name or 'none'}, agents={delegated or ['none']})."
            ),
        ),
    }
