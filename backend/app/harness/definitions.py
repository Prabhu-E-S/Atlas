"""Cross-phase typed contracts for tool definitions, execution context, and results."""

from __future__ import annotations

import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field

PermissionClass = Literal["read_only", "local_write", "external_write", "destructive"]
ToolResultStatus = Literal["success", "error", "denied", "approval_required"]
PolicyDecisionType = Literal["allow", "deny", "require_approval"]

_SNAKE_CASE_TOOL_RE = re.compile(r"^[a-z][a-z0-9_]{1,63}$")


def validate_tool_name(name: str) -> str:
    """Ensure registered tool names follow strict snake_case allow-list rules."""
    if not _SNAKE_CASE_TOOL_RE.match(name):
        raise ValueError(
            f"Tool name '{name}' must match snake_case ^[a-z][a-z0-9_]{{1,63}}$."
        )
    return name


@dataclass(slots=True)
class ToolExecutionContext:
    """Server-side execution metadata attached to every tool invocation."""

    request_id: str
    run_id: str
    graph_thread_id: str | None = None
    actor: Literal["user", "assistant", "system"] = "assistant"
    origin_untrusted: bool = True
    approval_id: UUID | None = None
    local_write_policy_enabled: bool = False
    reason: str | None = None


@dataclass(slots=True)
class ExecutionBudget:
    """Hard runtime, call-count, retry, and output byte caps for one execution run."""

    max_calls_per_run: int = 8
    max_run_runtime_seconds: float = 30.0
    max_output_bytes: int = 16384
    max_idempotent_retries: int = 2


@dataclass(slots=True)
class ToolHandlerResult:
    """Normalized internal data payload returned by trusted Python tool handlers."""

    data: dict[str, Any] = field(default_factory=dict)
    source_refs: list[str] = field(default_factory=list)


ToolHandler = Callable[
    [BaseModel, ToolExecutionContext],
    Awaitable[ToolHandlerResult] | ToolHandlerResult,
]


@dataclass(slots=True)
class ToolDefinition:
    """Trusted startup-registered tool metadata and callable handler."""

    name: str
    description: str
    input_schema: type[BaseModel]
    permission_class: PermissionClass
    owner: str
    handler: ToolHandler
    timeout_seconds: float = 10.0
    max_output_chars: int = 8192
    idempotent: bool = True

    def __post_init__(self) -> None:
        validate_tool_name(self.name)
        if not (0.05 <= self.timeout_seconds <= 60.0):
            raise ValueError("timeout_seconds must be between 0.05 and 60.0 seconds.")
        if not (64 <= self.max_output_chars <= 32768):
            raise ValueError("max_output_chars must be between 64 and 32768.")


class ToolDefinitionPublic(BaseModel):
    """JSON-safe tool metadata exposed for inspection (without internal callables)."""

    name: str
    description: str
    permission_class: PermissionClass
    timeout_seconds: float
    max_output_chars: int
    idempotent: bool
    owner: str
    input_json_schema: dict[str, Any]


class ToolResult(BaseModel):
    """Normalized, bounded harness return contract."""

    status: ToolResultStatus
    data: dict[str, Any] = Field(default_factory=dict)
    error_code: str | None = None
    source_refs: list[str] = Field(default_factory=list)
    execution_id: UUID
    payload_hash: str
    approval_id: UUID | None = None
    truncated: bool = False
