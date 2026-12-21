"""Pydantic schemas for persistent conversations, messages, and database health."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class DatabaseHealthStatus(BaseModel):
    """Non-sensitive PostgreSQL connectivity and migration readiness."""

    status: Literal["reachable", "unavailable", "not_configured"]
    schema_ready: bool
    context_schema_ready: bool = False
    documents_schema_ready: bool = False
    harness_schema_ready: bool = False
    workflows_schema_ready: bool = False
    agents_schema_ready: bool = False
    github_schema_ready: bool = False
    google_schema_ready: bool = False
    actions_schema_ready: bool = False
    scheduling_schema_ready: bool = False
    detail: str


class ConversationSummary(BaseModel):
    """Summary item returned in paginated conversation lists."""

    id: UUID
    title: str
    created_at: datetime
    updated_at: datetime
    message_count: int = 0


class ConversationListResponse(BaseModel):
    """Paginated list of saved conversations."""

    items: list[ConversationSummary]
    total: int
    limit: int
    offset: int
    has_more: bool


class MessageRecord(BaseModel):
    """Persisted user or assistant message returned by the API."""

    id: UUID
    conversation_id: UUID
    role: Literal["user", "assistant"]
    content: str
    status: Literal["completed", "incomplete", "error"]
    created_at: datetime
    metadata: dict[str, Any] | None = None


class ConversationDetailResponse(BaseModel):
    """Single conversation metadata plus paginated message history."""

    conversation: ConversationSummary
    messages: list[MessageRecord]
    total_messages: int
    limit: int
    offset: int
    has_more: bool


class CreateConversationRequest(BaseModel):
    """Optional explicit conversation creation payload."""

    model_config = ConfigDict(extra="forbid")

    title: str | None = Field(default=None, max_length=200)


class DeleteConversationResponse(BaseModel):
    """Confirmation payload returned after deleting a conversation."""

    deleted: bool = True
    conversation_id: UUID
