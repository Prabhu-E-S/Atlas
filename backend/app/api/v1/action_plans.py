"""Versioned /api/v1/action-plans endpoints for controlled Phase 12 task execution."""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, status
from pydantic import BaseModel

from app.api.deps import get_action_execution_service, get_action_planner_service
from app.schemas.actions import (
    ActionPlan,
    ActionPlanListResponse,
    CancelActionPlanRequest,
    CreateActionPlanRequest,
    ExecuteActionPlanRequest,
    LocalActionArtifactListResponse,
    ReconcileActionStepRequest,
    StepApprovalDecisionRequest,
    UpdateActionStepRequest,
)
from app.services.action_execution import ActionExecutionService
from app.services.action_planner import ActionPlannerService

router = APIRouter(prefix="/action-plans", tags=["action-plans"])


class RecoveryScanResponse(BaseModel):
    """Number of interrupted running steps transitioned to outcome_unknown on recovery."""

    recovered_steps: int


@router.get("", response_model=ActionPlanListResponse)
def list_action_plans(
    status_filter: Annotated[str | None, Query(alias="status")] = None,
    limit: int = Query(default=25, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    execution_service: ActionExecutionService = Depends(  # noqa: B008
        get_action_execution_service
    ),
) -> ActionPlanListResponse:
    """List persisted controlled action plans ordered newest-first."""
    return execution_service.list_plans(
        status_filter=status_filter,
        limit=limit,
        offset=offset,
    )


@router.post("", response_model=ActionPlan, status_code=status.HTTP_201_CREATED)
def create_action_plan(
    payload: CreateActionPlanRequest,
    planner_service: ActionPlannerService = Depends(get_action_planner_service),  # noqa: B008
) -> ActionPlan:
    """Convert user intent or structured step proposals into a validated ActionPlan."""
    return planner_service.create_plan(payload)


@router.get("/artifacts", response_model=LocalActionArtifactListResponse)
def list_local_artifacts(
    artifact_type: Annotated[str | None, Query()] = None,
    limit: int = Query(default=40, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    execution_service: ActionExecutionService = Depends(  # noqa: B008
        get_action_execution_service
    ),
) -> LocalActionArtifactListResponse:
    """List saved local workspace notes and unsent review drafts."""
    return execution_service.list_artifacts(
        artifact_type=artifact_type,
        limit=limit,
        offset=offset,
    )


@router.post("/recover", response_model=RecoveryScanResponse)
def recover_interrupted_plans(
    execution_service: ActionExecutionService = Depends(  # noqa: B008
        get_action_execution_service
    ),
) -> RecoveryScanResponse:
    """Recover any running steps left mid-flight after a crash to outcome_unknown."""
    return RecoveryScanResponse(recovered_steps=execution_service.recover_interrupted_plans())


@router.get("/{plan_id}", response_model=ActionPlan)
def get_action_plan(
    plan_id: UUID,
    execution_service: ActionExecutionService = Depends(  # noqa: B008
        get_action_execution_service
    ),
) -> ActionPlan:
    """Inspect a single ActionPlan and its step/approval/execution state."""
    return execution_service.get_plan(plan_id)


@router.patch("/{plan_id}/steps/{step_id}", response_model=ActionPlan)
def edit_action_step(
    plan_id: UUID,
    step_id: UUID,
    payload: UpdateActionStepRequest,
    planner_service: ActionPlannerService = Depends(get_action_planner_service),  # noqa: B008
) -> ActionPlan:
    """Edit step payload, recompute hash, and invalidate prior approvals if changed."""
    return planner_service.update_step(
        plan_id=plan_id,
        step_id=step_id,
        payload=payload,
    )


@router.post("/{plan_id}/steps/{step_id}/decide", response_model=ActionPlan)
def decide_action_step_approval(
    plan_id: UUID,
    step_id: UUID,
    payload: StepApprovalDecisionRequest,
    execution_service: ActionExecutionService = Depends(  # noqa: B008
        get_action_execution_service
    ),
) -> ActionPlan:
    """Approve or reject a pending step bound strictly to its canonical payload hash."""
    return execution_service.decide_step_approval(
        plan_id=plan_id,
        step_id=step_id,
        payload=payload,
    )


@router.post("/{plan_id}/execute", response_model=ActionPlan)
async def execute_action_plan(
    plan_id: UUID,
    payload: ExecuteActionPlanRequest | None = None,
    execution_service: ActionExecutionService = Depends(  # noqa: B008
        get_action_execution_service
    ),
) -> ActionPlan:
    """Execute ready/approved plan steps sequentially through ToolExecutionService."""
    return await execution_service.execute_plan(
        plan_id=plan_id,
        payload=payload,
    )


@router.post("/{plan_id}/steps/{step_id}/reconcile", response_model=ActionPlan)
def reconcile_action_step(
    plan_id: UUID,
    step_id: UUID,
    payload: ReconcileActionStepRequest,
    execution_service: ActionExecutionService = Depends(  # noqa: B008
        get_action_execution_service
    ),
) -> ActionPlan:
    """Reconcile an outcome_unknown step before allowing continuation or retry."""
    return execution_service.reconcile_step(
        plan_id=plan_id,
        step_id=step_id,
        payload=payload,
    )


@router.post("/{plan_id}/cancel", response_model=ActionPlan)
def cancel_action_plan(
    plan_id: UUID,
    payload: CancelActionPlanRequest | None = None,
    execution_service: ActionExecutionService = Depends(  # noqa: B008
        get_action_execution_service
    ),
) -> ActionPlan:
    """Cancel remaining pending/awaiting steps and explain non-rollback completed work."""
    return execution_service.cancel_plan(
        plan_id=plan_id,
        reason=payload.reason if payload else None,
    )
