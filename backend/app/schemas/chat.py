"""Pydantic schemas for local chat inference, streaming events, and capabilities."""

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.schemas.documents import DocumentCitation


class ChatHistoryMessage(BaseModel):
    """Prior turn passed by the client in Phase 03 prior to Phase 04 DB persistence."""

    model_config = ConfigDict(extra="forbid")

    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=8000)


class ChatOptions(BaseModel):
    """Bounded model generation options."""

    model_config = ConfigDict(extra="forbid")

    max_tokens: int = Field(default=512, ge=16, le=2048)
    temperature: float = Field(default=0.3, ge=0.0, le=1.0)


class ChatRequest(BaseModel):
    """Validated user chat request sent to /api/v1/chat."""

    model_config = ConfigDict(extra="forbid")

    conversation_id: str | None = Field(default=None, max_length=64)
    content: str = Field(min_length=1, max_length=32000)
    history: list[ChatHistoryMessage] = Field(default_factory=list, max_length=16)
    options: ChatOptions = Field(default_factory=ChatOptions)
    stream: bool = True
    use_documents: bool = False
    document_project_id: UUID | None = None
    document_ids: list[UUID] = Field(default_factory=list, max_length=20)

    @field_validator("content")
    @classmethod
    def validate_non_blank_content(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("Message content cannot be blank.")
        return stripped


class ChatResponse(BaseModel):
    """Non-streaming chat completion response."""

    request_id: str
    conversation_id: str
    model: str
    content: str
    finish_reason: Literal["stop", "length"] = "stop"
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    duration_ms: int
    citations: list[DocumentCitation] = Field(default_factory=list)


class ModelHealthStatus(BaseModel):
    """Safe health and readiness snapshot for the configured local model provider."""

    status: Literal["reachable", "unavailable", "not_configured"]
    provider: str
    model: str
    model_installed: bool
    installed_models: list[str] = Field(default_factory=list)
    detail: str


class ProviderCapabilityRecord(BaseModel):
    """Documented runtime capability record for the active local model."""

    provider: str
    model: str
    endpoint_mode: Literal["local_loopback", "unconfigured"]
    supports_streaming: bool
    supports_structured_output: bool
    supports_tool_calling: bool
    tool_execution_enabled: bool = False
    max_concurrent_requests: int
    timeout_seconds: float
    verified: bool
    notes: str
    health: ModelHealthStatus
