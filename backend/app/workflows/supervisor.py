"""Supervisor orchestration: sequential agent delegation, hard limits, and conflict detection."""

from __future__ import annotations

import re
import time
from dataclasses import dataclass
from typing import Any, Literal

from app.agents import (
    AgentDisagreement,
    AgentRegistry,
    AgentTaskInput,
    SpecializedAgentRunner,
)
from app.workflows.nodes import WorkflowDependencies
from app.workflows.nodes.intake import _append_event
from app.workflows.state import AgentWorkflowState

_POSITIVE_STANCES = frozenset(
    {"active", "on_track", "clear", "approved", "ready", "confirmed", "ahead"}
)
_NEGATIVE_STANCES = frozenset(
    {"blocked", "delayed", "at_risk", "conflicting", "superseded", "rejected", "cancelled"}
)
_POSITIVE_PHRASES = ("on track", "unblocked", "ahead of schedule", "approved", "no blockers")
_NEGATIVE_PHRASES = (
    "blocked",
    "delayed",
    "behind schedule",
    "slip",
    "conflict",
    "superseded",
    "at risk",
    "cancelled",
)
_ISO_DATE_RE = re.compile(r"\b20\d{2}-\d{2}-\d{2}\b")


@dataclass(frozen=True, slots=True)
class SupervisorDelegationLimits:
    """Hard caps preventing runaway agent loops or concurrent local model overload."""

    max_agents_per_request: int = 3
    max_delegation_depth: int = 1
    max_steps: int = 12
    max_runtime_seconds: float = 90.0
    max_context_chars: int = 12000


def limits_from_deps(deps: WorkflowDependencies) -> SupervisorDelegationLimits:
    return SupervisorDelegationLimits(
        max_agents_per_request=deps.settings.workflow_max_delegated_agents,
        max_delegation_depth=deps.settings.workflow_max_delegation_depth,
        max_steps=deps.settings.workflow_max_steps,
        max_runtime_seconds=deps.settings.workflow_timeout_seconds,
        max_context_chars=deps.settings.workflow_max_context_chars,
    )


def plan_delegated_agents(
    *,
    user_request: str,
    candidate_agents: list[str] | None,
    requested_tool_name: str | None,
    agent_registry: AgentRegistry,
    max_agents: int,
) -> list[str]:
    """Select an ordered, deduplicated subset of specialized roles within hard caps."""
    if requested_tool_name:
        return []

    low = user_request.lower()
    ordered: list[str] = []

    if candidate_agents:
        for name in candidate_agents:
            if agent_registry.get(name) is not None and name not in ordered:
                ordered.append(name)

    domain_signals: list[tuple[str, tuple[str, ...]]] = [
        (
            "project_agent",
            (
                "project",
                "blocker",
                "blockers",
                "milestone",
                "github",
                "pull request",
                "prs",
                "repo",
            ),
        ),
        (
            "research_agent",
            ("document", "pdf", "docx", "uploaded", "research", "paper", "cite", "citation"),
        ),
        (
            "planning_agent",
            (
                "plan",
                "prioritize",
                "priority",
                "deadline",
                "deadlines",
                "schedule",
                "calendar",
                "meeting",
                "meetings",
                "availability",
                "free window",
                "free slot",
            ),
        ),
        (
            "communication_agent",
            ("email", "emails", "gmail", "inbox", "message", "messages", "communication", "thread"),
        ),
    ]
    for agent_name, keywords in domain_signals:
        if any(kw in low for kw in keywords) and agent_name not in ordered:
            if agent_registry.get(agent_name) is not None:
                ordered.append(agent_name)

    return ordered[: max(1, max_agents)]


def _classify_claim_polarity(claim: str, explicit_stance: str | None) -> str | None:
    if explicit_stance:
        low_stance = explicit_stance.strip().lower()
        if low_stance in _POSITIVE_STANCES:
            return "positive"
        if low_stance in _NEGATIVE_STANCES:
            return "negative"
    low = claim.lower()
    if any(p in low for p in _NEGATIVE_PHRASES):
        return "negative"
    if any(p in low for p in _POSITIVE_PHRASES):
        return "positive"
    return None


def detect_agent_disagreements(agent_outputs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Surface opposing findings, conflicting dates, or uncertainty flags with provenance."""
    disagreements: list[dict[str, Any]] = []
    seen_topics: set[str] = set()

    # Collect structured positions per agent for cross-agent comparison.
    positions_all: list[dict[str, Any]] = []
    for out in agent_outputs:
        agent_name = str(out.get("agent_name") or "agent")
        for f in out.get("findings") or []:
            claim = str(f.get("claim") or "")
            refs = [str(r) for r in (f.get("evidence_refs") or []) if r]
            polarity = _classify_claim_polarity(claim, f.get("stance"))
            dates = _ISO_DATE_RE.findall(claim)
            positions_all.append(
                {
                    "agent_name": agent_name,
                    "claim": claim,
                    "evidence_refs": refs,
                    "basis": f.get("basis", "inference"),
                    "stance": f.get("stance"),
                    "polarity": polarity,
                    "dates": dates,
                }
            )

    # 1. Cross-agent stance divergence (e.g., on_track vs blocked/delayed across specialists).
    positives = [p for p in positions_all if p["polarity"] == "positive"]
    negatives = [p for p in positions_all if p["polarity"] == "negative"]
    for pos in positives:
        for neg in negatives:
            if pos["agent_name"] == neg["agent_name"]:
                continue
            topic = f"status_conflict:{pos['agent_name']}_vs_{neg['agent_name']}"
            if topic in seen_topics:
                continue
            seen_topics.add(topic)
            disagreements.append(
                AgentDisagreement(
                    topic="Project or schedule status disagreement across sources",
                    positions=[
                        {
                            "agent_name": pos["agent_name"],
                            "claim": pos["claim"],
                            "evidence_refs": pos["evidence_refs"],
                            "basis": pos["basis"],
                        },
                        {
                            "agent_name": neg["agent_name"],
                            "claim": neg["claim"],
                            "evidence_refs": neg["evidence_refs"],
                            "basis": neg["basis"],
                        },
                    ],
                    resolution_status="unresolved",
                    summary=(
                        f"{pos['agent_name']} reports '{pos['claim'][:130]}' while "
                        f"{neg['agent_name']} reports '{neg['claim'][:130]}'. Unresolved conflict."
                    ),
                ).model_dump(mode="json")
            )

    # 2. Explicit target-date mismatch across different agents.
    dated = [p for p in positions_all if p["dates"]]
    for i, left in enumerate(dated):
        for right in dated[i + 1 :]:
            if left["agent_name"] == right["agent_name"]:
                continue
            if set(left["dates"]) != set(right["dates"]):
                topic = f"date_conflict:{left['agent_name']}_vs_{right['agent_name']}"
                if topic in seen_topics:
                    continue
                seen_topics.add(topic)
                disagreements.append(
                    AgentDisagreement(
                        topic="Date or deadline discrepancy across sources",
                        positions=[
                            {
                                "agent_name": left["agent_name"],
                                "claim": left["claim"],
                                "evidence_refs": left["evidence_refs"],
                                "basis": left["basis"],
                            },
                            {
                                "agent_name": right["agent_name"],
                                "claim": right["claim"],
                                "evidence_refs": right["evidence_refs"],
                                "basis": right["basis"],
                            },
                        ],
                        resolution_status="unresolved",
                        summary=(
                            f"{left['agent_name']} cites date(s) {left['dates']} while "
                            f"{right['agent_name']} cites date(s) {right['dates']}."
                        ),
                    ).model_dump(mode="json")
                )

    return disagreements[:6]


async def supervisor_step_node(
    state: AgentWorkflowState, deps: WorkflowDependencies
) -> dict[str, Any]:
    """Execute one specialized agent sequentially under hard delegation limits."""
    limits = limits_from_deps(deps)
    steps = int(state.get("step_count", 0)) + 1
    idx = int(state.get("delegated_agent_index", 0))
    depth = int(state.get("delegation_depth", 1))
    delegated = list(state.get("delegated_agents") or [])

    if depth > limits.max_delegation_depth:
        return {
            "step_count": steps,
            "error_code": "delegation_depth_exceeded",
            "status": "failed",
            "events_log": _append_event(
                state,
                event_type="workflow_failed",
                node="supervisor_step",
                detail=(
                    f"Delegation depth {depth} exceeds ceiling {limits.max_delegation_depth}."
                ),
            ),
        }

    if steps >= int(state.get("max_steps", limits.max_steps)):
        return {
            "step_count": steps,
            "error_code": "workflow_max_steps_exceeded",
            "status": "failed",
            "events_log": _append_event(
                state,
                event_type="workflow_failed",
                node="supervisor_step",
                detail="Supervisor exceeded maximum workflow step limit.",
            ),
        }

    started_at = float(state.get("workflow_started_monotonic") or time.perf_counter())
    if (time.perf_counter() - started_at) > limits.max_runtime_seconds:
        return {
            "step_count": steps,
            "error_code": "workflow_timeout",
            "status": "failed",
            "events_log": _append_event(
                state,
                event_type="workflow_failed",
                node="supervisor_step",
                detail="Supervisor exceeded runtime budget before completing delegation.",
            ),
        }

    if idx >= len(delegated) or idx >= limits.max_agents_per_request:
        return {
            "step_count": steps,
            "events_log": _append_event(
                state,
                event_type="node_transition",
                node="supervisor_step",
                detail="All permitted delegated specialists completed within budget.",
            ),
        }

    agent_name = delegated[idx]
    spec = deps.agent_registry.get(agent_name)
    if spec is None:
        return {
            "delegated_agent_index": idx + 1,
            "step_count": steps,
            "events_log": _append_event(
                state,
                event_type="node_transition",
                node="supervisor_step",
                detail=f"Skipped unregistered agent '{agent_name}'.",
            ),
        }

    events = _append_event(
        state,
        event_type="agent_started",
        node="supervisor_step",
        detail=f"Delegating sequentially to '{agent_name}' ({spec.purpose[:80]}).",
    )
    runner = SpecializedAgentRunner()
    task_in = AgentTaskInput(
        query=str(state.get("user_request") or "")[:2000],
        request_id=state["request_id"],
        run_id=state["run_id"],
        graph_thread_id=state["graph_thread_id"],
    )
    out = await runner.run(spec=spec, raw_input=task_in, deps=deps)
    out_dict = out.model_dump(mode="json")

    for used_tool in out.tools_used:
        events = _append_event(
            {**state, "events_log": events},
            event_type="tool_completed",
            node=agent_name,
            detail=f"{agent_name} ran allow-listed tool '{used_tool}'.",
        )

    events = _append_event(
        {**state, "events_log": events},
        event_type="agent_completed",
        node="supervisor_step",
        detail=(
            f"'{agent_name}' emitted {len(out.findings)} finding(s), "
            f"{len(out.evidence_refs)} evidence ref(s), "
            f"{len(out.uncertainties)} uncertainty note(s)."
        ),
    )

    outputs = [*list(state.get("agent_outputs") or []), out_dict]
    refs = list(state.get("evidence_refs") or [])
    for ref in out.evidence_refs:
        if ref not in refs and len(refs) < 40:
            refs.append(ref)

    return {
        "delegated_agent_index": idx + 1,
        "agent_outputs": outputs,
        "evidence_refs": refs,
        "step_count": steps,
        "events_log": events,
    }


def route_after_supervisor_step(
    state: AgentWorkflowState,
    deps: WorkflowDependencies,
) -> Literal["supervisor_step", "aggregate_results", "handle_failure"]:
    """Continue sequentially to next permitted agent or proceed to aggregation."""
    if state.get("error_code"):
        return "handle_failure"
    limits = limits_from_deps(deps)
    steps = int(state.get("step_count", 0))
    if steps >= int(state.get("max_steps", limits.max_steps)):
        return "handle_failure"

    idx = int(state.get("delegated_agent_index", 0))
    delegated = list(state.get("delegated_agents") or [])
    if idx < len(delegated) and idx < limits.max_agents_per_request:
        return "supervisor_step"
    return "aggregate_results"


async def aggregate_results_node(
    state: AgentWorkflowState, deps: WorkflowDependencies
) -> dict[str, Any]:
    """Merge multi-agent findings with provenance and expose unresolved disagreements."""
    del deps
    steps = int(state.get("step_count", 0)) + 1
    outputs = list(state.get("agent_outputs") or [])
    disagreements = detect_agent_disagreements(outputs)

    summary_agent = (
        f"supervisor({','.join(state.get('delegated_agents') or [])})"
        if len(outputs) > 1
        else (outputs[0].get("agent_name") if outputs else state.get("selected_agent", "assistant"))
    )

    detail = (
        f"Aggregated {len(outputs)} agent result(s); "
        f"surfaced {len(disagreements)} unresolved disagreement(s)."
    )
    return {
        "selected_agent": str(summary_agent)[:64],
        "disagreements": disagreements,
        "step_count": steps,
        "events_log": _append_event(
            state,
            event_type="node_transition",
            node="aggregate_results",
            detail=detail,
        ),
    }
