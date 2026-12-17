"""ResearchAgent specification for indexed document retrieval and cited synthesis."""

from __future__ import annotations

from app.agents.base import (
    AgentContextRequirements,
    AgentSpec,
    AgentTaskInput,
    StructuredAgentOutput,
)
from app.harness.definitions import ExecutionBudget


def _build_research_args(task_input: AgentTaskInput) -> dict[str, object]:
    args: dict[str, object] = {"query": task_input.query[:300], "limit": 4}
    if task_input.project_id is not None:
        args["project_id"] = str(task_input.project_id)
    return args


RESEARCH_AGENT_SPEC = AgentSpec(
    name="research_agent",
    purpose="Retrieve relevant local document chunks and synthesize evidence-cited findings.",
    system_instructions=(
        "You are ATLAS ResearchAgent. Focus strictly on indexed local documents, excerpts, "
        "page/heading citations, and supporting source provenance. "
        "Mark missing information explicitly rather than extrapolating."
    ),
    input_schema=AgentTaskInput,
    output_schema=StructuredAgentOutput,
    allowed_tool_names=frozenset({"search_research_documents"}),
    context_requirements=AgentContextRequirements(
        allowed_entity_types=frozenset({"project", "decision", "source_record"}),
        allowed_source_types=frozenset(
            {"document", "pdf", "docx", "markdown", "md", "txt", "manual"}
        ),
        include_documents=True,
        max_entities=4,
        max_document_matches=4,
        max_context_chars=5500,
    ),
    max_execution_budget=ExecutionBudget(
        max_calls_per_run=3,
        max_run_runtime_seconds=20.0,
        max_output_bytes=8192,
        max_idempotent_retries=1,
    ),
    primary_tool_name="search_research_documents",
    build_primary_tool_args=_build_research_args,
)
