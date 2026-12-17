"""Pydantic API schemas for agent harness tools, approvals, and redacted audit events."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.harness.definitions import ToolDefinitionPublic


class ApprovalRequestRecord(BaseModel):
    """Persisted approval request bound to tool_name and payload_hash."""

    id: UUID
    tool_name: str
    permission_class: Literal["read_only", "local_write", "external_write", "destructive"]
    payload_json: dict[str, Any]
    payload_hash: str
    status: Literal["pending", "approved", "rejected", "expired", "consumed"]
    request_id: str | None = None
    graph_thread_id: str | None = None
    requested_by: str
    reason: str | None = None
    decision_note: str | None = None
    expires_at: datetime | None = None
    decided_at: datetime | None = None
    created_at: datetime
    updated_at: datetime


class ApprovalListResponse(BaseModel):
    """Paginated list of harness approval requests."""

    items: list[ApprovalRequestRecord]
    total: int
    limit: int
    offset: int
    has_more: bool


class ApprovalDecisionRequest(BaseModel):
    """Explicit user approval or rejection note."""

    model_config = ConfigDict(extra="forbid")

    note: str | None = Field(default=None, max_length=500)


class ToolListResponse(BaseModel):
    """List of trusted tools registered at application startup."""

    tools: list[ToolDefinitionPublic]
    external_mutations_enabled: bool


class AuditEventRecord(BaseModel):
    """Redacted audit log entry safe for UI and operator inspection."""

    id: UUID
    execution_id: UUID | None = None
    request_id: str | None = None
    graph_thread_id: str | None = None
    event_type: str
    tool_name: str | None = None
    status: str
    policy_decision: str | None = None
    summary: str
    details_json: dict[str, Any] | None = None
    created_at: datetime


class AuditListResponse(BaseModel):
    """Paginated list of redacted tool execution audit events."""

    items: list[AuditEventRecord]
    total: int
    limit: int
    offset: int
    has_more: bool


class HarnessTestExecuteRequest(BaseModel):
    """Controlled test-only invocation payload routed through ToolExecutionService."""

    model_config = ConfigDict(extra="forbid")

    tool_name: str = Field(min_length=1, max_length=64)
    arguments: dict[str, Any] = Field(default_factory=dict)
    approval_id: UUID | None = None
