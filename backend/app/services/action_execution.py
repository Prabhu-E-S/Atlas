"""Controlled Phase 12 step execution state machine, idempotency, cancellation, and recovery."""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID

from fastapi import status
from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError

from app.core.config import Settings
from app.core.errors import AtlasAPIError, DatabaseUnavailableError
from app.database.engine import DatabaseManager
from app.database.models.actions import (
    ActionPlanRow,
    ActionStepRow,
    LocalActionArtifactRow,
)
from app.database.models.runtime import ApprovalRequest, AuditEvent
from app.harness.approval_service import ApprovalService, compute_payload_hash
from app.harness.definitions import ToolExecutionContext
from app.harness.executor import RunBudgetTracker, ToolExecutionService
from app.harness.registry import ToolRegistry
from app.schemas.actions import (
    ActionPlan,
    ActionPlanListResponse,
    ExecuteActionPlanRequest,
    LocalActionArtifactListResponse,
    LocalActionArtifactRecord,
    ReconcileActionStepRequest,
    StepApprovalDecisionRequest,
)
from app.services.action_planner import plan_to_schema


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _derive_plan_status(steps: list[ActionStepRow], current_status: str) -> str:
    if current_status == "cancelled":
        return "cancelled"
    statuses = [s.status for s in steps]
    if any(st == "outcome_unknown" for st in statuses):
        return "outcome_unknown"
    if any(st == "running" for st in statuses):
        return "running"
    if statuses and all(st in {"completed", "reconciled"} for st in statuses):
        return "completed"
    done_count = sum(1 for st in statuses if st in {"completed", "reconciled"})
    if any(st in {"failed", "rejected"} for st in statuses):
        return "partial" if done_count > 0 else "failed"
    if any(st == "awaiting_approval" for st in statuses):
        return "awaiting_approval"
    if done_count > 0 and any(st in {"pending", "approved"} for st in statuses):
        return "partial"
    if any(st in {"pending", "approved"} for st in statuses):
        return "ready"
    return current_status


class ActionExecutionService:
    """Executes validated ActionPlan steps strictly through ToolExecutionService."""

    def __init__(
        self,
        *,
        settings: Settings,
        db_manager: DatabaseManager,
        registry: ToolRegistry,
        approval_service: ApprovalService,
        tool_executor: ToolExecutionService,
    ) -> None:
        self._settings = settings
        self._db = db_manager
        self._registry = registry
        self._approvals = approval_service
        self._executor = tool_executor

    def _ensure_ready(self) -> None:
        health = self._db.check_health()
        if health.status != "reachable" or not health.actions_schema_ready:
            raise DatabaseUnavailableError(health.detail)

    def _load_plan_dto(self, session, plan_id: UUID) -> ActionPlan:
        plan = session.get(ActionPlanRow, plan_id)
        if plan is None:
            raise AtlasAPIError(
                code="action_plan_not_found",
                message="Action plan was not found.",
                status_code=status.HTTP_404_NOT_FOUND,
            )
        steps = list(
            session.scalars(
                select(ActionStepRow)
                .where(ActionStepRow.plan_id == plan.id)
                .order_by(ActionStepRow.step_index.asc())
            ).all()
        )
        appr_ids = [s.approval_id for s in steps if s.approval_id is not None]
        approvals_map = (
            {
                a.id: a
                for a in session.scalars(
                    select(ApprovalRequest).where(ApprovalRequest.id.in_(appr_ids))
                ).all()
            }
            if appr_ids
            else {}
        )
        return plan_to_schema(plan, steps, approvals_map)

    def get_plan(self, plan_id: UUID) -> ActionPlan:
        """Return one ActionPlan with ordered steps and approval statuses."""
        self._ensure_ready()
        with self._db.session_scope() as session:
            return self._load_plan_dto(session, plan_id)

    def list_plans(
        self,
        *,
        status_filter: str | None = None,
        limit: int = 25,
        offset: int = 0,
    ) -> ActionPlanListResponse:
        """List persisted ActionPlans ordered newest-first."""
        self._ensure_ready()
        try:
            with self._db.session_scope() as session:
                stmt = select(ActionPlanRow)
                count_stmt = select(func.count(ActionPlanRow.id))
                if status_filter:
                    stmt = stmt.where(ActionPlanRow.status == status_filter)
                    count_stmt = count_stmt.where(ActionPlanRow.status == status_filter)
                total = int(session.scalar(count_stmt) or 0)
                plans = list(
                    session.scalars(
                        stmt.order_by(ActionPlanRow.created_at.desc())
                        .limit(limit)
                        .offset(offset)
                    ).all()
                )
                plan_ids = [p.id for p in plans]
                all_steps = (
                    list(
                        session.scalars(
                            select(ActionStepRow)
                            .where(ActionStepRow.plan_id.in_(plan_ids))
                            .order_by(ActionStepRow.step_index.asc())
                        ).all()
                    )
                    if plan_ids
                    else []
                )
                steps_by_plan: dict[UUID, list[ActionStepRow]] = {pid: [] for pid in plan_ids}
                for st in all_steps:
                    steps_by_plan.setdefault(st.plan_id, []).append(st)

                appr_ids = [s.approval_id for s in all_steps if s.approval_id is not None]
                approvals_map = (
                    {
                        a.id: a
                        for a in session.scalars(
                            select(ApprovalRequest).where(ApprovalRequest.id.in_(appr_ids))
                        ).all()
                    }
                    if appr_ids
                    else {}
                )
                items = [
                    plan_to_schema(p, steps_by_plan.get(p.id, []), approvals_map)
                    for p in plans
                ]
                return ActionPlanListResponse(
                    items=items,
                    total=total,
                    limit=limit,
                    offset=offset,
                    has_more=(offset + len(items)) < total,
                )
        except SQLAlchemyError as exc:
            raise DatabaseUnavailableError(str(exc)) from exc

    def list_artifacts(
        self,
        *,
        artifact_type: str | None = None,
        limit: int = 40,
        offset: int = 0,
    ) -> LocalActionArtifactListResponse:
        """List saved local workspace notes and unsent drafts."""
        self._ensure_ready()
        with self._db.session_scope() as session:
            stmt = select(LocalActionArtifactRow)
            count_stmt = select(func.count(LocalActionArtifactRow.id))
            if artifact_type:
                stmt = stmt.where(LocalActionArtifactRow.artifact_type == artifact_type)
                count_stmt = count_stmt.where(
                    LocalActionArtifactRow.artifact_type == artifact_type
                )
            total = int(session.scalar(count_stmt) or 0)
            rows = list(
                session.scalars(
                    stmt.order_by(LocalActionArtifactRow.created_at.desc())
                    .limit(limit)
                    .offset(offset)
                ).all()
            )
            return LocalActionArtifactListResponse(
                items=[
                    LocalActionArtifactRecord(
                        id=r.id,
                        artifact_type=r.artifact_type,  # type: ignore[arg-type]
                        title=r.title,
                        body=r.body,
                        recipient=r.recipient,
                        channel=r.channel,
                        status=r.status,  # type: ignore[arg-type]
                        project_id=r.project_id,
                        task_id=r.task_id,
                        source_record_id=r.source_record_id,
                        created_at=r.created_at,
                        updated_at=r.updated_at,
                    )
                    for r in rows
                ],
                total=total,
            )

    def decide_step_approval(
        self,
        *,
        plan_id: UUID,
        step_id: UUID,
        payload: StepApprovalDecisionRequest,
    ) -> ActionPlan:
        """Explicitly approve or reject a pending step bound to its exact payload hash."""
        self._ensure_ready()
        approval_id: UUID | None = None
        with self._db.session_scope() as session:
            plan = session.get(ActionPlanRow, plan_id)
            step = session.get(ActionStepRow, step_id)
            if plan is None or step is None or step.plan_id != plan.id:
                raise AtlasAPIError(
                    code="action_step_not_found",
                    message="Action plan step was not found.",
                    status_code=status.HTTP_404_NOT_FOUND,
                )
            if plan.status == "cancelled" or step.status == "cancelled":
                raise AtlasAPIError(
                    code="action_plan_cancelled",
                    message="Cancelled action plan steps cannot be approved.",
                    status_code=status.HTTP_409_CONFLICT,
                )
            current_hash = compute_payload_hash(step.tool_name, dict(step.arguments_json or {}))
            if (
                payload.expected_payload_hash is not None
                and payload.expected_payload_hash != current_hash
            ):
                raise AtlasAPIError(
                    code="approval_payload_mismatch",
                    message=(
                        "Step arguments changed since the approval card was loaded; "
                        "refresh and review before approving."
                    ),
                    status_code=status.HTTP_409_CONFLICT,
                )
            if step.approval_id is None:
                raise AtlasAPIError(
                    code="approval_not_found",
                    message="Step has no pending approval record.",
                    status_code=status.HTTP_409_CONFLICT,
                )
            approval_id = step.approval_id

        if payload.decision == "approve":
            self._approvals.approve(approval_id, note=payload.note)
        else:
            self._approvals.reject(approval_id, note=payload.note)

        with self._db.session_scope() as session:
            plan = session.get(ActionPlanRow, plan_id)
            step = session.get(ActionStepRow, step_id)
            assert plan is not None and step is not None
            step.status = "approved" if payload.decision == "approve" else "rejected"
            step.updated_at = _utc_now()
            steps = list(
                session.scalars(select(ActionStepRow).where(ActionStepRow.plan_id == plan.id)).all()
            )
            plan.status = _derive_plan_status(steps, plan.status)
            plan.updated_at = _utc_now()
            session.flush()
            return self._load_plan_dto(session, plan.id)

    async def execute_plan(
        self,
        *,
        plan_id: UUID,
        payload: ExecuteActionPlanRequest | None = None,
    ) -> ActionPlan:
        """Execute eligible plan steps sequentially through ATLAS ToolExecutionService."""
        self._ensure_ready()
        req = payload or ExecuteActionPlanRequest()
        tracker = RunBudgetTracker()

        with self._db.session_scope() as session:
            plan = session.get(ActionPlanRow, plan_id)
            if plan is None:
                raise AtlasAPIError(
                    code="action_plan_not_found",
                    message="Action plan was not found.",
                    status_code=status.HTTP_404_NOT_FOUND,
                )
            if plan.status == "cancelled":
                raise AtlasAPIError(
                    code="action_plan_cancelled",
                    message="Cancelled plans cannot execute pending steps.",
                    status_code=status.HTTP_409_CONFLICT,
                )
            steps = list(
                session.scalars(
                    select(ActionStepRow)
                    .where(ActionStepRow.plan_id == plan.id)
                    .order_by(ActionStepRow.step_index.asc())
                ).all()
            )
            if req.step_id is not None and not any(s.id == req.step_id for s in steps):
                raise AtlasAPIError(
                    code="action_step_not_found",
                    message="Target step was not found in this action plan.",
                    status_code=status.HTTP_404_NOT_FOUND,
                )

        for step_snapshot in steps:
            if req.step_id is not None and step_snapshot.id != req.step_id:
                continue

            with self._db.session_scope() as session:
                plan = session.get(ActionPlanRow, plan_id)
                step = session.get(ActionStepRow, step_snapshot.id)
                assert plan is not None and step is not None
                if plan.status == "cancelled" or step.status == "cancelled":
                    raise AtlasAPIError(
                        code="action_plan_cancelled",
                        message="Plan was cancelled; remaining pending steps will not execute.",
                        status_code=status.HTTP_409_CONFLICT,
                    )
                if step.status in {"completed", "reconciled"}:
                    continue
                if step.status == "outcome_unknown":
                    raise AtlasAPIError(
                        code="action_outcome_unknown_reconcile_required",
                        message=(
                            f"Step '{step.target}' has status outcome_unknown and must be "
                            "reconciled against provider state before retrying."
                        ),
                        status_code=status.HTTP_409_CONFLICT,
                    )
                if step.status in {"rejected", "failed"}:
                    break

                if step.status == "awaiting_approval":
                    can_auto_local = (
                        step.risk_class == "local_reversible"
                        and req.allow_configured_local_writes
                        and self._settings.harness_local_writes_auto_allowed
                        and not plan.untrusted_input_present
                    )
                    if not can_auto_local:
                        step.error_code = "approval_required"
                        step.result_summary = (
                            "Awaiting explicit payload-hash user approval before execution."
                        )
                        all_steps_now = list(
                            session.scalars(
                                select(ActionStepRow).where(ActionStepRow.plan_id == plan.id)
                            ).all()
                        )
                        plan.status = _derive_plan_status(all_steps_now, plan.status)
                        break

                # Prerequisite check
                all_steps = list(
                    session.scalars(
                        select(ActionStepRow).where(ActionStepRow.plan_id == plan.id)
                    ).all()
                )
                done_indices = {
                    str(s.step_index)
                    for s in all_steps
                    if s.status in {"completed", "reconciled"}
                }
                unmet = [p for p in (step.prerequisites_json or []) if str(p) not in done_indices]
                if unmet:
                    step.status = "failed"
                    step.error_code = "action_prerequisite_unmet"
                    step.result_summary = f"Unmet prerequisite step(s): {', '.join(unmet)}."
                    plan.status = _derive_plan_status(all_steps, plan.status)
                    break

                # Recompute hash to catch any out-of-band tamper before running
                live_hash = compute_payload_hash(step.tool_name, dict(step.arguments_json or {}))
                if live_hash != step.payload_hash:
                    step.status = "awaiting_approval"
                    step.error_code = "approval_payload_mismatch"
                    step.result_summary = (
                        "Step payload hash changed; prior authorization invalidated."
                    )
                    plan.status = "awaiting_approval"
                    break

                # Transition to running BEFORE invoking harness tool side effects
                was_awaiting = step.status == "awaiting_approval"
                step.status = "running"
                step.started_at = _utc_now()
                plan.status = "running"
                step_args = dict(step.arguments_json or {})
                tool_name = step.tool_name
                step_approval_id = None if was_awaiting else step.approval_id
                step_risk = step.risk_class
                untrusted_origin = plan.untrusted_input_present
                step_reason = (
                    f"Plan step #{step.step_index} | Target: {step.target} | "
                    f"Effect: {step.expected_effects}"
                )

            ctx = ToolExecutionContext(
                request_id=f"plan:{plan_id}:step:{step_snapshot.step_index}",
                run_id=f"plan:{plan_id}",
                actor="user",
                origin_untrusted=untrusted_origin,
                approval_id=step_approval_id,
                local_write_policy_enabled=bool(
                    req.allow_configured_local_writes
                    and self._settings.harness_local_writes_auto_allowed
                ),
                reason=step_reason[:240],
            )
            result = await self._executor.execute(
                tool_name=tool_name,
                raw_args=step_args,
                context=ctx,
                budget_tracker=tracker,
            )

            with self._db.session_scope() as session:
                plan = session.get(ActionPlanRow, plan_id)
                step = session.get(ActionStepRow, step_snapshot.id)
                assert plan is not None and step is not None
                step.execution_id = result.execution_id
                now = _utc_now()

                if result.status == "success":
                    step.status = "completed"
                    step.error_code = None
                    step.result_data_json = dict(result.data)
                    step.result_summary = (
                        f"Executed '{step.tool_name}' cleanly on {step.target}."
                    )
                    step.evidence_refs = list(result.source_refs or step.evidence_refs or [])
                    step.completed_at = now
                elif result.status == "approval_required":
                    step.status = "awaiting_approval"
                    step.approval_id = result.approval_id
                    step.error_code = result.error_code
                    step.result_summary = "Awaiting explicit payload-hash user approval."
                elif (
                    result.status == "error"
                    and step_risk == "external_write"
                    and result.error_code
                    in {"tool_timeout", "outcome_unknown", "tool_execution_error"}
                ):
                    step.status = "outcome_unknown"
                    step.error_code = result.error_code or "outcome_unknown"
                    step.result_summary = (
                        "Ambiguous external execution outcome (timeout/crash); reconcile "
                        "against provider state before retrying."
                    )
                    session.add(
                        AuditEvent(
                            event_type="action_step.outcome_unknown",
                            execution_id=result.execution_id,
                            tool_name=step.tool_name,
                            status="outcome_unknown",
                            summary=step.result_summary,
                            details_json={
                                "plan_id": str(plan.id),
                                "step_id": str(step.id),
                                "idempotency_key": step.idempotency_key,
                            },
                        )
                    )
                else:
                    step.status = "failed"
                    step.error_code = result.error_code
                    detail_msg = str(result.data.get("detail") or result.error_code or "Failed")
                    step.result_summary = detail_msg[:400]
                    step.completed_at = now

                all_steps = list(
                    session.scalars(
                        select(ActionStepRow).where(ActionStepRow.plan_id == plan.id)
                    ).all()
                )
                plan.status = _derive_plan_status(all_steps, plan.status)
                if plan.status == "completed":
                    plan.completed_at = now
                plan.updated_at = now
                session.flush()

                if result.status != "success":
                    break

        with self._db.session_scope() as session:
            return self._load_plan_dto(session, plan_id)

    def reconcile_step(
        self,
        *,
        plan_id: UUID,
        step_id: UUID,
        payload: ReconcileActionStepRequest,
    ) -> ActionPlan:
        """Resolve an `outcome_unknown` or crashed `running` step before allowing continuation."""
        self._ensure_ready()
        with self._db.session_scope() as session:
            plan = session.get(ActionPlanRow, plan_id)
            step = session.get(ActionStepRow, step_id)
            if plan is None or step is None or step.plan_id != plan.id:
                raise AtlasAPIError(
                    code="action_step_not_found",
                    message="Action plan step was not found.",
                    status_code=status.HTTP_404_NOT_FOUND,
                )
            if step.status not in {"outcome_unknown", "running"}:
                raise AtlasAPIError(
                    code="action_step_not_ambiguous",
                    message=(
                        "Only outcome_unknown/running steps can reconcile "
                        f"(found '{step.status}')."
                    ),
                    status_code=status.HTTP_409_CONFLICT,
                )

            now = _utc_now()
            if payload.resolved_status == "completed":
                step.status = "reconciled"
                step.error_code = None
                step.completed_at = now
                ref = payload.provider_ref or "verified"
                step.result_summary = (
                    payload.note
                    or f"Reconciled against external state as completed ({ref})."
                )
                if payload.provider_ref:
                    refs = list(step.evidence_refs or [])
                    if payload.provider_ref not in refs:
                        refs.append(payload.provider_ref)
                    step.evidence_refs = refs
            else:
                # Never reuse old approval for external/unknown retry
                step.approval_id = None
                step.status = (
                    "awaiting_approval" if step.risk_class != "read_only" else "pending"
                )
                step.error_code = "reconciled_as_failed"
                step.result_summary = (
                    payload.note or "Reconciled as not applied; fresh approval required to retry."
                )

            session.add(
                AuditEvent(
                    event_type="action_step.reconciled",
                    tool_name=step.tool_name,
                    status=step.status,
                    summary=f"Reconciled step '{step.target}' as {payload.resolved_status}.",
                    details_json={
                        "plan_id": str(plan.id),
                        "step_id": str(step.id),
                        "resolved_status": payload.resolved_status,
                        "provider_ref": payload.provider_ref,
                    },
                )
            )
            steps = list(
                session.scalars(select(ActionStepRow).where(ActionStepRow.plan_id == plan.id)).all()
            )
            plan.status = _derive_plan_status(steps, "ready")
            if plan.status == "completed":
                plan.completed_at = now
            plan.updated_at = now
            session.flush()
            return self._load_plan_dto(session, plan.id)

    def cancel_plan(self, *, plan_id: UUID, reason: str | None = None) -> ActionPlan:
        """Cancel pending/awaiting steps while preserving history and non-rollback warnings."""
        self._ensure_ready()
        now = _utc_now()
        with self._db.session_scope() as session:
            plan = session.get(ActionPlanRow, plan_id)
            if plan is None:
                raise AtlasAPIError(
                    code="action_plan_not_found",
                    message="Action plan was not found.",
                    status_code=status.HTTP_404_NOT_FOUND,
                )
            if plan.status == "completed":
                raise AtlasAPIError(
                    code="action_plan_already_completed",
                    message="Completed action plan cannot be cancelled.",
                    status_code=status.HTTP_409_CONFLICT,
                )

            steps = list(
                session.scalars(
                    select(ActionStepRow)
                    .where(ActionStepRow.plan_id == plan.id)
                    .order_by(ActionStepRow.step_index.asc())
                ).all()
            )

            completed_notes: list[str] = []
            cancelled_count = 0
            for step in steps:
                if step.status in {"completed", "reconciled"}:
                    completed_notes.append(
                        f"Step #{step.step_index + 1} ({step.tool_name} on {step.target})"
                    )
                elif step.status in {"pending", "awaiting_approval", "approved"}:
                    step.status = "cancelled"
                    step.updated_at = now
                    cancelled_count += 1
                    if step.approval_id is not None:
                        appr = session.get(ApprovalRequest, step.approval_id)
                        if appr is not None and appr.status in {"pending", "approved"}:
                            appr.status = "rejected"
                            appr.decision_note = "Cancelled with parent action plan."
                            appr.updated_at = now

            if completed_notes:
                rollback_warning = (
                    "Completed steps cannot be automatically rolled back and remain in history: "
                    + "; ".join(completed_notes)
                )
            else:
                rollback_warning = "No prior steps executed; no side effects require rollback."

            plan.status = "cancelled"
            plan.cancellation_reason = (reason or "Cancelled by user.").strip()
            plan.rollback_warning = rollback_warning
            plan.cancelled_at = now
            plan.updated_at = now

            session.add(
                AuditEvent(
                    event_type="action_plan.cancelled",
                    status="cancelled",
                    summary=(
                        f"Cancelled plan '{plan.title[:60]}' "
                        f"({cancelled_count} pending step(s) stopped)."
                    ),
                    details_json={
                        "plan_id": str(plan.id),
                        "cancelled_steps": cancelled_count,
                        "completed_steps_not_rolled_back": completed_notes,
                    },
                )
            )
            session.flush()
            return self._load_plan_dto(session, plan.id)

    def recover_interrupted_plans(self) -> int:
        """Scan for steps left in `running` after an unexpected restart and mark ambiguous."""
        health = self._db.check_health()
        if health.status != "reachable" or not health.actions_schema_ready:
            return 0
        now = _utc_now()
        recovered = 0
        with self._db.session_scope() as session:
            stuck = list(
                session.scalars(
                    select(ActionStepRow).where(ActionStepRow.status == "running")
                ).all()
            )
            touched_plans: set[UUID] = set()
            for step in stuck:
                step.status = (
                    "outcome_unknown"
                    if step.risk_class in {"external_write", "local_reversible"}
                    else "failed"
                )
                step.error_code = "process_interrupted_running_step"
                step.result_summary = (
                    "Execution was interrupted mid-step; reconcile state before retrying."
                )
                step.updated_at = now
                touched_plans.add(step.plan_id)
                recovered += 1
                session.add(
                    AuditEvent(
                        event_type="action_step.outcome_unknown",
                        tool_name=step.tool_name,
                        status=step.status,
                        summary=step.result_summary,
                        details_json={"plan_id": str(step.plan_id), "step_id": str(step.id)},
                    )
                )
            for pid in touched_plans:
                plan = session.get(ActionPlanRow, pid)
                if plan is not None:
                    p_steps = list(
                        session.scalars(
                            select(ActionStepRow).where(ActionStepRow.plan_id == pid)
                        ).all()
                    )
                    plan.status = _derive_plan_status(p_steps, plan.status)
                    plan.updated_at = now
        return recovered
