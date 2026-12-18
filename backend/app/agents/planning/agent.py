"""PlanningAgent specification for task prioritization, deadlines, and calendar timing."""

from __future__ import annotations

from app.agents.base import (
    AgentContextRequirements,
    AgentSpec,
    AgentTaskInput,
    StructuredAgentOutput,
)
from app.harness.definitions import ExecutionBudget


def _build_planning_args(task_input: AgentTaskInput) -> dict[str, object]:
    args: dict[str, object] = {"window_days": 14, "include_blocked": True}
    if task_input.project_id is not None:
        args["project_id"] = str(task_input.project_id)
    return args


PLANNING_AGENT_SPEC = AgentSpec(
    name="planning_agent",
    purpose="Prioritize tasks and deadlines against calendar availability and schedule conflicts.",
    system_instructions=(
        "You are ATLAS PlanningAgent. Prioritize open and blocked tasks by urgency and due date, "
        "account for upcoming calendar events, and flag conflicting deadlines explicitly."
    ),
    input_schema=AgentTaskInput,
    output_schema=StructuredAgentOutput,
    allowed_tool_names=frozenset(
        {
            "query_planning_schedule",
            "list_calendar_events",
            "find_schedule_windows",
        }
    ),
    context_requirements=AgentContextRequirements(
        allowed_entity_types=frozenset({"task", "calendar_event", "project", "decision"}),
        allowed_source_types=frozenset(
            {"calendar", "google_calendar", "manual", "local", "task", "github"}
        ),
        include_documents=False,
        max_entities=10,
        max_document_matches=0,
        max_context_chars=4500,
    ),
    max_execution_budget=ExecutionBudget(
        max_calls_per_run=3,
        max_run_runtime_seconds=15.0,
        max_output_bytes=8192,
        max_idempotent_retries=1,
    ),
    primary_tool_name="query_planning_schedule",
    build_primary_tool_args=_build_planning_args,
)
