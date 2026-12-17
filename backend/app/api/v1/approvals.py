"""Versioned /api/v1/approvals endpoints for harness tools, approvals, and audits."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request

from app.api.deps import (
    get_approval_service,
    get_tool_execution_service,
    get_tool_registry,
)
from app.core.config import Settings, get_settings
from app.core.errors import resolve_request_id
from app.harness.approval_service import ApprovalService
from app.harness.definitions import ToolExecutionContext, ToolResult
from app.harness.executor import ToolExecutionService
from app.harness.registry import ToolRegistry
from app.schemas.harness import (
    ApprovalDecisionRequest,
    ApprovalListResponse,
    ApprovalRequestRecord,
    AuditListResponse,
    HarnessTestExecuteRequest,
    ToolListResponse,
)

router = APIRouter(prefix="/approvals", tags=["approvals"])


@router.get("", response_model=ApprovalListResponse)
def list_approvals(
    status_filter: str | None = Query(default=None, alias="status"),  # noqa: B008
    limit: int = Query(default=30, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    approval_service: ApprovalService = Depends(get_approval_service),  # noqa: B008
) -> ApprovalListResponse:
    """List pending and historical harness approval requests."""
    return approval_service.list_approvals(
        status_filter=status_filter,
        limit=limit,
        offset=offset,
    )


@router.get("/tools", response_model=ToolListResponse)
def list_registered_tools(
    registry: ToolRegistry = Depends(get_tool_registry),  # noqa: B008
    settings: Settings = Depends(get_settings),  # noqa: B008
) -> ToolListResponse:
    """Return startup-registered allow-listed tools and external mutation state."""
    return ToolListResponse(
        tools=registry.list_public(),
        external_mutations_enabled=settings.harness_external_writes_enabled,
    )


@router.get("/audit", response_model=AuditListResponse)
def list_audit_events(
    limit: int = Query(default=40, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    approval_service: ApprovalService = Depends(get_approval_service),  # noqa: B008
) -> AuditListResponse:
    """Return redacted tool execution and approval audit events."""
    return approval_service.list_audit_events(limit=limit, offset=offset)


@router.post("/test-execute", response_model=ToolResult)
async def execute_harness_test_tool(
    payload: HarnessTestExecuteRequest,
    request: Request,
    executor: ToolExecutionService = Depends(get_tool_execution_service),  # noqa: B008
) -> ToolResult:
    """Invoke an allow-listed tool via ToolExecutionService for diagnostics/testing."""
    req_id = resolve_request_id(request)
    ctx = ToolExecutionContext(
        request_id=req_id,
        run_id=req_id,
        actor="user",
        origin_untrusted=False,
        approval_id=payload.approval_id,
    )
    return await executor.execute(
        tool_name=payload.tool_name,
        raw_args=payload.arguments,
        context=ctx,
    )


@router.post("/{approval_id}/approve", response_model=ApprovalRequestRecord)
def approve_action(
    approval_id: UUID,
    payload: ApprovalDecisionRequest | None = None,
    approval_service: ApprovalService = Depends(get_approval_service),  # noqa: B008
) -> ApprovalRequestRecord:
    """Explicitly approve a pending payload-hash bound tool request."""
    note = payload.note if payload else None
    return approval_service.approve(approval_id, note=note)


@router.post("/{approval_id}/reject", response_model=ApprovalRequestRecord)
def reject_action(
    approval_id: UUID,
    payload: ApprovalDecisionRequest | None = None,
    approval_service: ApprovalService = Depends(get_approval_service),  # noqa: B008
) -> ApprovalRequestRecord:
    """Explicitly reject a pending payload-hash bound tool request."""
    note = payload.note if payload else None
    return approval_service.reject(approval_id, note=note)
