"""ProjectAgent specification for project health, blockers, decisions, and GitHub sources."""

from __future__ import annotations

from app.agents.base import (
    AgentContextRequirements,
    AgentSpec,
    AgentTaskInput,
    StructuredAgentOutput,
)
from app.harness.definitions import ExecutionBudget


def _build_project_args(task_input: AgentTaskInput) -> dict[str, object]:
    args: dict[str, object] = {"query": task_input.query[:200], "limit": 5}
    if task_input.project_id is not None:
        args["project_id"] = str(task_input.project_id)
    return args


PROJECT_AGENT_SPEC = AgentSpec(
    name="project_agent",
    purpose=(
        "Assess project health, blocked tasks, conflicting decisions, and GitHub source status."
    ),
    system_instructions=(
        "You are ATLAS ProjectAgent. Focus strictly on project milestones, open/blocked tasks, "
        "architectural decisions, and GitHub repository/PR/issue source records. "
        "Do not speculate beyond observed records."
    ),
    input_schema=AgentTaskInput,
    output_schema=StructuredAgentOutput,
    allowed_tool_names=frozenset(
        {
            "read_project_status",
            "get_workspace_overview",
            "list_repositories",
            "get_repository_activity",
            "list_open_issues",
            "get_pull_request_summary",
        }
    ),
    context_requirements=AgentContextRequirements(
        allowed_entity_types=frozenset({"project", "task", "decision", "source_record"}),
        allowed_source_types=frozenset(
            {
                "github",
                "github_repo",
                "github_issue",
                "github_pr",
                "github_commit",
                "manual",
                "local",
                "repo",
            }
        ),
        include_documents=False,
        max_entities=8,
        max_document_matches=0,
        max_context_chars=4500,
    ),
    max_execution_budget=ExecutionBudget(
        max_calls_per_run=3,
        max_run_runtime_seconds=15.0,
        max_output_bytes=8192,
        max_idempotent_retries=1,
    ),
    primary_tool_name="read_project_status",
    build_primary_tool_args=_build_project_args,
)
