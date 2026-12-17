"""Versioned /api/v1/workflows endpoints for LangGraph runs, streaming, and resume."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import StreamingResponse

from app.api.deps import get_agent_workflow_service
from app.core.errors import resolve_request_id
from app.services.agent_workflow_service import AgentWorkflowService
from app.workflows.state import (
    AgentRunListResponse,
    AgentRunRecord,
    WorkflowResumeRequest,
    WorkflowStartRequest,
)

router = APIRouter(prefix="/workflows", tags=["workflows"])


@router.get("/runs", response_model=AgentRunListResponse)
def list_workflow_runs(
    limit: int = Query(default=25, ge=1, le=50),
    offset: int = Query(default=0, ge=0),
    workflow_service: AgentWorkflowService = Depends(get_agent_workflow_service),  # noqa: B008
) -> AgentRunListResponse:
    """List persisted LangGraph workflow runs ordered by latest activity."""
    return workflow_service.list_runs(limit=limit, offset=offset)


@router.get("/runs/{run_id}", response_model=AgentRunRecord)
def get_workflow_run(
    run_id: UUID,
    workflow_service: AgentWorkflowService = Depends(get_agent_workflow_service),  # noqa: B008
) -> AgentRunRecord:
    """Inspect a single persisted workflow run and its step timeline."""
    return workflow_service.get_run(run_id)


@router.post("/runs", response_model=AgentRunRecord)
async def start_workflow_run(
    payload: WorkflowStartRequest,
    request: Request,
    workflow_service: AgentWorkflowService = Depends(get_agent_workflow_service),  # noqa: B008
) -> AgentRunRecord | StreamingResponse:
    """Start a checkpointed LangGraph workflow run (JSON or SSE event stream)."""
    req_id = resolve_request_id(request)
    if payload.stream:
        return StreamingResponse(
            workflow_service.stream_events(
                request_id=req_id,
                user_request=payload.user_request,
                conversation_id=payload.conversation_id,
                delegated_agents=payload.delegated_agents,
            ),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
                "X-Request-ID": req_id,
            },
        )
    return await workflow_service.start_run(
        request_id=req_id,
        user_request=payload.user_request,
        conversation_id=payload.conversation_id,
        delegated_agents=payload.delegated_agents,
    )


@router.post("/runs/{run_id}/resume", response_model=AgentRunRecord)
async def resume_workflow_run(
    run_id: UUID,
    payload: WorkflowResumeRequest,
    workflow_service: AgentWorkflowService = Depends(get_agent_workflow_service),  # noqa: B008
) -> AgentRunRecord:
    """Resume a paused workflow thread after explicit user approval or rejection."""
    return await workflow_service.resume_run(
        run_id=run_id,
        decision=payload.decision,
        note=payload.note,
    )
