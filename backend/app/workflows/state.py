"""Bounded LangGraph workflow state, Pydantic API schemas, and SSE contracts."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal, TypedDict
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

WorkflowIntent = Literal[
    "chat",
    "workspace_read",
    "document_qa",
    "action_request",
    "multi_agent_synthesis",
]
WorkflowRunStatus = Literal["running", "paused_approval", "completed", "failed", "rejected"]
WorkflowEventType = Literal[
    "workflow_started",
    "node_transition",
    "agent_started",
    "agent_completed",
    "assistant_token",
    "tool_started",
    "tool_completed",
    "approval_required",
    "workflow_paused",
    "workflow_completed",
    "workflow_failed",
]


class AgentWorkflowState(TypedDict, total=False):
    """Explicit bounded graph state stored cleanly in LangGraph checkpoints."""

    request_id: str
    run_id: str
    conversation_id: str | None
    graph_thread_id: str
    user_request: str
    intent: WorkflowIntent
    selected_agent: str
    delegated_agents: list[str]
    delegated_agent_index: int
    delegation_depth: int
    context_summary: dict[str, Any]
    plan: list[str]
    requested_tool_name: str | None
    requested_tool_args: dict[str, Any]
    tool_calls_completed: list[dict[str, Any]]
    agent_outputs: list[dict[str, Any]]
    disagreements: list[dict[str, Any]]
    evidence_refs: list[str]
    pending_approval_id: str | None
    approval_decision: Literal["approved", "rejected"] | None
    approval_note: str | None
    messages: list[dict[str, str]]
    final_response: str
    step_count: int
    max_steps: int
    workflow_started_monotonic: float
    error_code: str | None
    status: WorkflowRunStatus
    events_log: list[dict[str, Any]]


class StructuredRouteDecision(BaseModel):
    """Validated LLM structured routing output with deterministic fallback."""

    model_config = ConfigDict(extra="ignore")

    intent: WorkflowIntent = "chat"
    selected_agent: str = "assistant"
    delegated_agents: list[str] = Field(default_factory=list, max_length=4)
    plan_steps: list[str] = Field(default_factory=list, max_length=6)
    tool_name: str | None = None
    tool_arguments: dict[str, Any] = Field(default_factory=dict)


class WorkflowStartRequest(BaseModel):
    """Request to start a new checkpointed LangGraph workflow run."""

    model_config = ConfigDict(extra="forbid")

    user_request: str = Field(min_length=1, max_length=4000)
    conversation_id: UUID | None = None
    delegated_agents: list[str] | None = Field(default=None, max_length=4)
    stream: bool = False


class WorkflowResumeRequest(BaseModel):
    """User decision to approve or reject a paused approval interrupt and resume the graph."""

    model_config = ConfigDict(extra="forbid")

    decision: Literal["approved", "rejected"]
    note: str | None = Field(default=None, max_length=500)
    stream: bool = False


class AgentRunRecord(BaseModel):
    """Durable workflow run summary persisted in PostgreSQL."""

    id: UUID
    request_id: str
    conversation_id: UUID | None = None
    graph_thread_id: str
    user_request: str
    intent: str | None = None
    selected_agent: str | None = None
    status: WorkflowRunStatus
    pending_approval_id: UUID | None = None
    plan_summary: list[str] = Field(default_factory=list)
    delegated_agents: list[str] = Field(default_factory=list)
    agent_outputs: list[dict[str, Any]] = Field(default_factory=list)
    disagreements: list[dict[str, Any]] = Field(default_factory=list)
    workflow_events: list[dict[str, Any]] = Field(default_factory=list)
    final_response: str | None = None
    error_code: str | None = None
    step_count: int = 0
    started_at: datetime
    completed_at: datetime | None = None
    updated_at: datetime


class AgentRunListResponse(BaseModel):
    """Paginated list of workflow runs."""

    items: list[AgentRunRecord]
    total: int
    limit: int
    offset: int
    has_more: bool
