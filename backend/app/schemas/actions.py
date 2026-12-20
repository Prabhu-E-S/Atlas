"""Pydantic schemas for Phase 12 ActionPlan, ActionStep, ActionProposal, and local artifacts."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

ActionRiskClass = Literal["read_only", "local_reversible", "external_write", "destructive"]
ActionPlanStatus = Literal[
    "draft",
    "awaiting_approval",
    "ready",
    "running",
    "completed",
    "partial",
    "failed",
    "cancelled",
    "outcome_unknown",
]
ActionStepStatus = Literal[
    "pending",
    "awaiting_approval",
    "approved",
    "rejected",
    "running",
    "completed",
    "failed",
    "cancelled",
    "outcome_unknown",
    "reconciled",
]


class ActionProposal(BaseModel):
    """Proposed action step input validated strictly against registered ATLAS tools."""

    model_config = ConfigDict(extra="forbid")

    action_type: str = Field(min_length=2, max_length=64)
    tool_name: str | None = Field(default=None, min_length=2, max_length=64)
    target: str = Field(min_length=1, max_length=255)
    arguments: dict[str, Any] = Field(default_factory=dict)
    prerequisites: list[str] = Field(default_factory=list, max_length=10)
    expected_effects: str = Field(min_length=3, max_length=1000)
    account_label: str | None = Field(default=None, max_length=200)
    evidence_refs: list[str] = Field(default_factory=list, max_length=15)


class ActionStep(BaseModel):
    """Serialized durable ActionStep bound to payload_hash, approval, and idempotency."""

    id: UUID
    plan_id: UUID
    step_index: int
    action_type: str
    tool_name: str
    target: str
    arguments: dict[str, Any] = Field(default_factory=dict)
    payload_hash: str
    risk_class: ActionRiskClass
    prerequisites: list[str] = Field(default_factory=list)
    expected_effects: str
    idempotency_key: str
    account_label: str | None = None
    reversible: bool = True
    status: ActionStepStatus
    approval_id: UUID | None = None
    approval_status: str | None = None
    approval_expires_at: datetime | None = None
    execution_id: UUID | None = None
    result_summary: str | None = None
    result_data: dict[str, Any] | None = None
    error_code: str | None = None
    evidence_refs: list[str] = Field(default_factory=list)
    started_at: datetime | None = None
    completed_at: datetime | None = None
    created_at: datetime
    updated_at: datetime


class ActionPlan(BaseModel):
    """Serialized controlled task execution plan with ordered durable steps."""

    id: UUID
    title: str
    user_request: str
    summary: str
    status: ActionPlanStatus
    source_context_refs: list[str] = Field(default_factory=list)
    untrusted_input_present: bool = False
    project_id: UUID | None = None
    cancellation_reason: str | None = None
    rollback_warning: str | None = None
    steps: list[ActionStep] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime
    completed_at: datetime | None = None
    cancelled_at: datetime | None = None


class ActionPlanListResponse(BaseModel):
    """Paginated list of Phase 12 controlled action plans."""

    items: list[ActionPlan]
    total: int
    limit: int
    offset: int
    has_more: bool


class CreateActionPlanRequest(BaseModel):
    """Create a validated multi-step ActionPlan from user intent or explicit proposals."""

    model_config = ConfigDict(extra="forbid")

    user_request: str = Field(min_length=2, max_length=2000)
    title: str | None = Field(default=None, max_length=300)
    project_id: UUID | None = None
    source_context_refs: list[str] = Field(default_factory=list, max_length=20)
    untrusted_input_present: bool = False
    proposals: list[ActionProposal] = Field(default_factory=list, max_length=12)


class UpdateActionStepRequest(BaseModel):
    """Edit step arguments/effects (recomputes payload_hash and invalidates prior approval)."""

    model_config = ConfigDict(extra="forbid")

    arguments: dict[str, Any]
    target: str | None = Field(default=None, min_length=1, max_length=255)
    expected_effects: str | None = Field(default=None, min_length=3, max_length=1000)


class ExecuteActionPlanRequest(BaseModel):
    """Execute ready/approved steps in sequence through ToolExecutionService."""

    model_config = ConfigDict(extra="forbid")

    step_id: UUID | None = None
    allow_configured_local_writes: bool = True


class StepApprovalDecisionRequest(BaseModel):
    """Explicit approval or rejection for a specific ActionStep payload hash."""

    model_config = ConfigDict(extra="forbid")

    decision: Literal["approve", "reject"]
    expected_payload_hash: str | None = Field(default=None, max_length=128)
    note: str | None = Field(default=None, max_length=500)


class ReconcileActionStepRequest(BaseModel):
    """Resolve an `outcome_unknown` step after reconciling external/provider state."""

    model_config = ConfigDict(extra="forbid")

    resolved_status: Literal["completed", "failed"]
    note: str | None = Field(default=None, max_length=500)
    provider_ref: str | None = Field(default=None, max_length=255)


class CancelActionPlanRequest(BaseModel):
    """Cancel remaining pending/awaiting steps on a plan cleanly."""

    model_config = ConfigDict(extra="forbid")

    reason: str | None = Field(default=None, max_length=500)


class LocalActionArtifactRecord(BaseModel):
    """Safe persisted local workspace note or unsent draft produced via Phase 12 tools."""

    id: UUID
    artifact_type: Literal["local_note", "unsent_draft"]
    title: str
    body: str
    recipient: str | None = None
    channel: str | None = None
    status: Literal["saved", "unsent_review", "discarded"]
    project_id: UUID | None = None
    task_id: UUID | None = None
    source_record_id: UUID | None = None
    created_at: datetime
    updated_at: datetime


class LocalActionArtifactListResponse(BaseModel):
    """Paginated list of local workspace notes and unsent drafts."""

    items: list[LocalActionArtifactRecord]
    total: int
