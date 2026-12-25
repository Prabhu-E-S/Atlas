"""ActionPlan creation, tool schema validation, and edit-invalidated approval hashing."""

from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

from fastapi import status
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from app.core.config import Settings
from app.core.errors import AtlasAPIError, DatabaseUnavailableError
from app.database.engine import DatabaseManager
from app.database.models.actions import ActionPlanRow, ActionStepRow
from app.database.models.knowledge import Project
from app.database.models.runtime import ApprovalRequest, AuditEvent
from app.harness.approval_service import ApprovalService, compute_payload_hash
from app.harness.definitions import ToolDefinition
from app.harness.registry import ToolRegistry
from app.schemas.actions import (
    ActionPlan,
    ActionProposal,
    ActionRiskClass,
    ActionStep,
    CreateActionPlanRequest,
    UpdateActionStepRequest,
)

_ACTION_TO_TOOL: dict[str, str] = {
    "create_local_task": "create_local_task",
    "update_local_task_status": "update_local_task_status",
    "save_local_note": "save_local_note",
    "prepare_unsent_draft": "prepare_unsent_draft",
}


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _as_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


def map_permission_to_risk(permission_class: str) -> ActionRiskClass:
    """Translate harness ToolDefinition permission_class to Phase 12 risk_class."""
    if permission_class == "read_only":
        return "read_only"
    if permission_class == "local_write":
        return "local_reversible"
    if permission_class == "destructive":
        return "destructive"
    return "external_write"


def _step_to_schema(
    row: ActionStepRow,
    approvals_by_id: dict[UUID, ApprovalRequest],
) -> ActionStep:
    appr = approvals_by_id.get(row.approval_id) if row.approval_id else None
    return ActionStep(
        id=row.id,
        plan_id=row.plan_id,
        step_index=row.step_index,
        action_type=row.action_type,
        tool_name=row.tool_name,
        target=row.target,
        arguments=dict(row.arguments_json or {}),
        payload_hash=row.payload_hash,
        risk_class=row.risk_class,  # type: ignore[arg-type]
        prerequisites=[str(x) for x in (row.prerequisites_json or [])],
        expected_effects=row.expected_effects,
        idempotency_key=row.idempotency_key,
        account_label=row.account_label,
        reversible=row.reversible,
        status=row.status,  # type: ignore[arg-type]
        approval_id=row.approval_id,
        approval_status=appr.status if appr else None,
        approval_expires_at=_as_utc(appr.expires_at) if appr else None,
        execution_id=row.execution_id,
        result_summary=row.result_summary,
        result_data=dict(row.result_data_json) if row.result_data_json else None,
        error_code=row.error_code,
        evidence_refs=[str(r) for r in (row.evidence_refs or [])],
        started_at=_as_utc(row.started_at),
        completed_at=_as_utc(row.completed_at),
        created_at=_as_utc(row.created_at) or _utc_now(),
        updated_at=_as_utc(row.updated_at) or _utc_now(),
    )


def plan_to_schema(
    plan: ActionPlanRow,
    steps: list[ActionStepRow],
    approvals_by_id: dict[UUID, ApprovalRequest],
) -> ActionPlan:
    """Serialize ORM ActionPlanRow + ordered ActionStepRows into ActionPlan DTO."""
    ordered = sorted(steps, key=lambda s: s.step_index)
    return ActionPlan(
        id=plan.id,
        title=plan.title,
        user_request=plan.user_request,
        summary=plan.summary,
        status=plan.status,  # type: ignore[arg-type]
        source_context_refs=[str(r) for r in (plan.source_context_refs or [])],
        untrusted_input_present=plan.untrusted_input_present,
        project_id=plan.project_id,
        cancellation_reason=plan.cancellation_reason,
        rollback_warning=plan.rollback_warning,
        steps=[_step_to_schema(step, approvals_by_id) for step in ordered],
        created_at=_as_utc(plan.created_at) or _utc_now(),
        updated_at=_as_utc(plan.updated_at) or _utc_now(),
        completed_at=_as_utc(plan.completed_at),
        cancelled_at=_as_utc(plan.cancelled_at),
    )


class ActionPlannerService:
    """Converts intents or explicit proposals into validated, hash-bound ActionPlans."""

    def __init__(
        self,
        *,
        settings: Settings,
        db_manager: DatabaseManager,
        registry: ToolRegistry,
        approval_service: ApprovalService,
    ) -> None:
        self._settings = settings
        self._db = db_manager
        self._registry = registry
        self._approvals = approval_service

    def _ensure_ready(self) -> None:
        health = self._db.check_health()
        if health.status != "reachable" or not health.actions_schema_ready:
            raise DatabaseUnavailableError(health.detail)

    def _derive_default_proposals(self, req: CreateActionPlanRequest) -> list[ActionProposal]:
        """Generate deterministic safe local ActionProposals from user_request."""
        text = req.user_request.strip()
        low = text.lower()
        clean_title = re.sub(r"\s+", " ", text)[:85]
        proj_str = str(req.project_id) if req.project_id else None
        proposals: list[ActionProposal] = []

        if any(kw in low for kw in ("draft", "reply", "email", "message")):
            email_match = re.search(r"[\w.+-]+@[\w-]+\.[\w.-]+", text)
            recipient = email_match.group(0) if email_match else "recipient@local.review"
            draft_args: dict[str, Any] = {
                "recipient": recipient,
                "subject": f"Draft: {clean_title[:60]}",
                "body": f"Draft prepared for review based on request:\n{text}",
                "channel": "email",
            }
            if proj_str:
                draft_args["project_id"] = proj_str
            proposals.append(
                ActionProposal(
                    action_type="prepare_unsent_draft",
                    tool_name="prepare_unsent_draft",
                    target=f"unsent_draft:{recipient}",
                    arguments=draft_args,
                    prerequisites=[],
                    expected_effects=(
                        f"Saves an unsent local email draft to '{recipient}' for review "
                        "(never transmits externally)."
                    ),
                    account_label="local-workspace",
                    evidence_refs=list(req.source_context_refs),
                )
            )

        wants_task = any(
            kw in low for kw in ("task", "todo", "follow up", "followup", "track")
        )
        if wants_task or not proposals:
            is_urgent = any(u in low for u in ("urgent", "asap", "high"))
            task_args: dict[str, Any] = {
                "title": clean_title,
                "priority": "high" if is_urgent else "medium",
                "source_note": f"Planned from request: {clean_title}",
            }
            if proj_str:
                task_args["project_id"] = proj_str
            proposals.append(
                ActionProposal(
                    action_type="create_local_task",
                    tool_name="create_local_task",
                    target=f"task:{clean_title[:50]}",
                    arguments=task_args,
                    prerequisites=[],
                    expected_effects=f"Creates local ATLAS task '{clean_title}'.",
                    account_label="local-workspace",
                    evidence_refs=list(req.source_context_refs),
                )
            )

        if any(kw in low for kw in ("note", "summary", "document", "log")):
            note_args: dict[str, Any] = {
                "title": f"Note: {clean_title[:60]}",
                "body": f"Action plan workspace note:\n{text}",
            }
            if proj_str:
                note_args["project_id"] = proj_str
            proposals.append(
                ActionProposal(
                    action_type="save_local_note",
                    tool_name="save_local_note",
                    target=f"note:{clean_title[:50]}",
                    arguments=note_args,
                    prerequisites=[str(len(proposals) - 1)] if proposals else [],
                    expected_effects="Saves a persistent local Markdown note in ATLAS workspace.",
                    account_label="local-workspace",
                    evidence_refs=list(req.source_context_refs),
                )
            )

        return proposals

    def _validate_proposal(
        self,
        proposal: ActionProposal,
        *,
        idempotency_key: str,
    ) -> tuple[ToolDefinition, dict[str, Any], str, ActionRiskClass]:
        candidate_tool = proposal.tool_name or _ACTION_TO_TOOL.get(
            proposal.action_type, proposal.action_type
        )
        tool = self._registry.get(candidate_tool)
        if tool is None:
            raise AtlasAPIError(
                code="action_tool_not_registered",
                message=(
                    f"Action tool '{candidate_tool}' is not in the startup-frozen "
                    "ATLAS ToolRegistry."
                ),
                status_code=status.HTTP_400_BAD_REQUEST,
            )

        raw_args = dict(proposal.arguments or {})
        if (
            "idempotency_key" in tool.input_schema.model_fields
            and not raw_args.get("idempotency_key")
        ):
            raw_args["idempotency_key"] = idempotency_key

        try:
            validated = tool.input_schema.model_validate(raw_args)
        except ValidationError as exc:
            raise AtlasAPIError(
                code="action_invalid_arguments",
                message=(
                    f"Step arguments failed schema validation for '{tool.name}': "
                    f"{exc.error_count()} error(s)."
                ),
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            ) from exc

        normalized_args = validated.model_dump(mode="json")
        payload_hash = compute_payload_hash(tool.name, normalized_args)
        risk_class = map_permission_to_risk(tool.permission_class)
        return tool, normalized_args, payload_hash, risk_class

    def _initial_step_needs_approval(
        self,
        risk_class: ActionRiskClass,
        *,
        untrusted_input_present: bool = False,
    ) -> bool:
        if risk_class == "read_only":
            return False
        if risk_class == "local_reversible":
            if untrusted_input_present:
                return True
            return not self._settings.harness_local_writes_auto_allowed
        return True

    def create_plan(self, req: CreateActionPlanRequest) -> ActionPlan:
        """Create and persist a schema-validated, hash-bound ActionPlan."""
        self._ensure_ready()
        proposals = req.proposals or self._derive_default_proposals(req)
        if not proposals:
            raise AtlasAPIError(
                code="action_plan_empty",
                message="Action plan requires at least one validated step proposal.",
                status_code=status.HTTP_400_BAD_REQUEST,
            )

        plan_id = uuid4()
        now = _utc_now()
        step_specs: list[dict[str, Any]] = []
        any_awaiting_approval = False

        for idx, prop in enumerate(proposals):
            idemp_key = f"act_{plan_id.hex[:12]}_{idx}_{uuid4().hex[:8]}"
            tool, normalized_args, payload_hash, risk_class = self._validate_proposal(
                prop,
                idempotency_key=idemp_key,
            )
            needs_approval = self._initial_step_needs_approval(
                risk_class,
                untrusted_input_present=req.untrusted_input_present,
            )
            if needs_approval:
                any_awaiting_approval = True
            step_specs.append(
                {
                    "id": uuid4(),
                    "step_index": idx,
                    "action_type": prop.action_type,
                    "tool": tool,
                    "target": prop.target.strip(),
                    "normalized_args": normalized_args,
                    "payload_hash": payload_hash,
                    "risk_class": risk_class,
                    "prerequisites": list(prop.prerequisites),
                    "expected_effects": prop.expected_effects.strip(),
                    "idempotency_key": idemp_key,
                    "account_label": prop.account_label or "local-workspace",
                    "reversible": risk_class in {"read_only", "local_reversible"},
                    "needs_approval": needs_approval,
                    "evidence_refs": list(prop.evidence_refs or req.source_context_refs),
                }
            )

        # Create pending approvals before writing steps so FK approval_id binds cleanly.
        for spec in step_specs:
            if spec["needs_approval"]:
                reason = (
                    f"Target: {spec['target']} | "
                    f"Account: {spec['account_label']} | "
                    f"Effect: {spec['expected_effects']}"
                )
                appr = self._approvals.create_pending_approval(
                    tool_name=spec["tool"].name,
                    permission_class=spec["tool"].permission_class,
                    normalized_args=spec["normalized_args"],
                    payload_hash=spec["payload_hash"],
                    request_id=f"plan:{plan_id}",
                    requested_by="assistant",
                    reason=reason[:500],
                )
                spec["approval_id"] = appr.id
            else:
                spec["approval_id"] = None

        plan_status = "awaiting_approval" if any_awaiting_approval else "ready"
        title = (req.title or req.user_request.strip().splitlines()[0])[:280]
        summary = f"{len(step_specs)}-step controlled plan ({plan_status})."

        try:
            with self._db.session_scope() as session:
                if req.project_id is not None and session.get(Project, req.project_id) is None:
                    raise AtlasAPIError(
                        code="project_not_found",
                        message="Target project does not exist.",
                        status_code=status.HTTP_404_NOT_FOUND,
                    )
                plan_row = ActionPlanRow(
                    id=plan_id,
                    title=title,
                    user_request=req.user_request.strip(),
                    summary=summary,
                    status=plan_status,
                    source_context_refs=list(req.source_context_refs),
                    untrusted_input_present=req.untrusted_input_present,
                    project_id=req.project_id,
                    created_at=now,
                    updated_at=now,
                )
                session.add(plan_row)
                session.flush()

                step_rows: list[ActionStepRow] = []
                for spec in step_specs:
                    s_row = ActionStepRow(
                        id=spec["id"],
                        plan_id=plan_id,
                        step_index=spec["step_index"],
                        action_type=spec["action_type"],
                        tool_name=spec["tool"].name,
                        target=spec["target"],
                        arguments_json=spec["normalized_args"],
                        payload_hash=spec["payload_hash"],
                        risk_class=spec["risk_class"],
                        prerequisites_json=spec["prerequisites"],
                        expected_effects=spec["expected_effects"],
                        idempotency_key=spec["idempotency_key"],
                        account_label=spec["account_label"],
                        reversible=spec["reversible"],
                        status="awaiting_approval" if spec["needs_approval"] else "pending",
                        approval_id=spec["approval_id"],
                        evidence_refs=spec["evidence_refs"],
                        created_at=now,
                        updated_at=now,
                    )
                    session.add(s_row)
                    step_rows.append(s_row)

                session.add(
                    AuditEvent(
                        event_type="action_plan.created",
                        status=plan_status,
                        summary=f"Created {len(step_rows)}-step action plan '{title[:80]}'.",
                        details_json={
                            "plan_id": str(plan_id),
                            "untrusted_input_present": req.untrusted_input_present,
                        },
                    )
                )
                session.flush()

                appr_ids = [s.approval_id for s in step_rows if s.approval_id is not None]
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
                return plan_to_schema(plan_row, step_rows, approvals_map)
        except AtlasAPIError:
            raise
        except SQLAlchemyError as exc:
            raise DatabaseUnavailableError(str(exc)) from exc

    def update_step(
        self,
        *,
        plan_id: UUID,
        step_id: UUID,
        payload: UpdateActionStepRequest,
    ) -> ActionPlan:
        """Edit step payload, recompute hash, and invalidate prior approvals if changed."""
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
            if step.status in {"completed", "reconciled", "running", "cancelled"}:
                raise AtlasAPIError(
                    code="action_step_immutable",
                    message=f"Cannot edit step in status '{step.status}'.",
                    status_code=status.HTTP_409_CONFLICT,
                )

            tool = self._registry.get(step.tool_name)
            if tool is None:
                raise AtlasAPIError(
                    code="action_tool_not_registered",
                    message=f"Registered tool '{step.tool_name}' is unavailable.",
                    status_code=status.HTTP_400_BAD_REQUEST,
                )

            new_args = dict(payload.arguments)
            if (
                "idempotency_key" in tool.input_schema.model_fields
                and not new_args.get("idempotency_key")
            ):
                new_args["idempotency_key"] = step.idempotency_key

            try:
                validated = tool.input_schema.model_validate(new_args)
            except ValidationError as exc:
                raise AtlasAPIError(
                    code="action_invalid_arguments",
                    message=(
                        "Edited arguments failed schema validation: "
                        f"{exc.error_count()} error(s)."
                    ),
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                ) from exc

            normalized_args = validated.model_dump(mode="json")
            new_hash = compute_payload_hash(tool.name, normalized_args)
            payload_changed = new_hash != step.payload_hash

            step.arguments_json = normalized_args
            if payload.target is not None:
                step.target = payload.target.strip()
            if payload.expected_effects is not None:
                step.expected_effects = payload.expected_effects.strip()
            step.payload_hash = new_hash
            step.updated_at = _utc_now()

            if payload_changed:
                if step.approval_id is not None:
                    old_appr = session.get(ApprovalRequest, step.approval_id)
                    if old_appr is not None and old_appr.status in {"pending", "approved"}:
                        old_appr.status = "rejected"
                        old_appr.decision_note = (
                            "Invalidated automatically when step payload changed."
                        )
                        old_appr.updated_at = _utc_now()
                    session.add(
                        AuditEvent(
                            event_type="approval.invalidated_by_edit",
                            tool_name=step.tool_name,
                            status="rejected",
                            summary=(
                                f"Invalidated prior approval after step '{step.target}' "
                                "was edited."
                            ),
                            details_json={
                                "plan_id": str(plan.id),
                                "step_id": str(step.id),
                                "new_payload_hash": new_hash,
                            },
                        )
                    )
                step.approval_id = None
                if step.risk_class != "read_only":
                    step.status = "awaiting_approval"

            session.flush()

        # Issue fresh pending approval outside session if required
        fresh_approval_id: UUID | None = None
        with self._db.session_scope() as session:
            step = session.get(ActionStepRow, step_id)
            if step is not None and step.status == "awaiting_approval" and step.approval_id is None:
                tool = self._registry.get(step.tool_name)
                if tool is not None:
                    acct = step.account_label or "local-workspace"
                    reason = (
                        f"Target: {step.target} | Account: {acct} | "
                        f"Effect: {step.expected_effects}"
                    )
                    appr = self._approvals.create_pending_approval(
                        tool_name=tool.name,
                        permission_class=tool.permission_class,
                        normalized_args=dict(step.arguments_json or {}),
                        payload_hash=step.payload_hash,
                        request_id=f"plan:{plan_id}",
                        requested_by="user",
                        reason=reason[:500],
                    )
                    fresh_approval_id = appr.id

        with self._db.session_scope() as session:
            plan = session.get(ActionPlanRow, plan_id)
            step = session.get(ActionStepRow, step_id)
            assert plan is not None and step is not None
            if fresh_approval_id is not None:
                step.approval_id = fresh_approval_id
            steps = list(
                session.scalars(select(ActionStepRow).where(ActionStepRow.plan_id == plan.id)).all()
            )
            if any(s.status == "awaiting_approval" for s in steps):
                plan.status = "awaiting_approval"
            elif any(s.status in {"pending", "approved"} for s in steps):
                plan.status = "ready"
            plan.updated_at = _utc_now()
            session.flush()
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
