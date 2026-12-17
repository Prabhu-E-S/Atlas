"""Approval lifecycle management bound strictly to exact canonical payload hashes."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Literal
from uuid import UUID

from fastapi import status
from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError

from app.core.errors import AtlasAPIError, DatabaseUnavailableError
from app.database.engine import DatabaseManager
from app.database.models.runtime import ApprovalRequest, AuditEvent
from app.harness.audit import AuditRecorder, redact_sensitive_value
from app.schemas.harness import (
    ApprovalListResponse,
    ApprovalRequestRecord,
    AuditEventRecord,
    AuditListResponse,
)


def _as_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def compute_payload_hash(tool_name: str, normalized_args: dict[str, Any]) -> str:
    """Compute a deterministic SHA-256 hash covering tool name and exact arguments."""
    canonical = json.dumps(
        {"tool_name": tool_name, "arguments": normalized_args},
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        default=str,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


@dataclass(slots=True)
class ApprovalVerificationResult:
    """Outcome of verifying an approval ID against exact tool name and payload hash."""

    valid: bool
    code: str
    reason: str
    approval_status: str | None = None


def _to_approval_record(row: ApprovalRequest) -> ApprovalRequestRecord:
    perm: Literal["read_only", "local_write", "external_write", "destructive"]
    if row.permission_class in ("read_only", "local_write", "external_write", "destructive"):
        perm = row.permission_class  # type: ignore[assignment]
    else:
        perm = "external_write"

    st: Literal["pending", "approved", "rejected", "expired", "consumed"]
    if row.status in ("pending", "approved", "rejected", "expired", "consumed"):
        st = row.status  # type: ignore[assignment]
    else:
        st = "pending"

    return ApprovalRequestRecord(
        id=row.id,
        tool_name=row.tool_name,
        permission_class=perm,
        payload_json=dict(row.payload_json or {}),
        payload_hash=row.payload_hash,
        status=st,
        request_id=row.request_id,
        graph_thread_id=row.graph_thread_id,
        requested_by=row.requested_by,
        reason=row.reason,
        decision_note=row.decision_note,
        expires_at=_as_utc(row.expires_at),
        decided_at=_as_utc(row.decided_at),
        created_at=_as_utc(row.created_at) or datetime.now(UTC),
        updated_at=_as_utc(row.updated_at) or datetime.now(UTC),
    )


def _to_audit_record(row: AuditEvent) -> AuditEventRecord:
    return AuditEventRecord(
        id=row.id,
        execution_id=row.execution_id,
        request_id=row.request_id,
        graph_thread_id=row.graph_thread_id,
        event_type=row.event_type,
        tool_name=row.tool_name,
        status=row.status,
        policy_decision=row.policy_decision,
        summary=row.summary,
        details_json=row.details_json,
        created_at=_as_utc(row.created_at) or datetime.now(UTC),
    )


class ApprovalService:
    """Manages approval requests, payload-hash verification, and audit listings."""

    def __init__(self, db_manager: DatabaseManager) -> None:
        self._db = db_manager
        self._audit = AuditRecorder()

    def _ensure_ready(self) -> None:
        health = self._db.check_health()
        if health.status != "reachable" or not health.harness_schema_ready:
            raise DatabaseUnavailableError(health.detail)

    def create_pending_approval(
        self,
        *,
        tool_name: str,
        permission_class: str,
        normalized_args: dict[str, Any],
        payload_hash: str,
        request_id: str | None = None,
        graph_thread_id: str | None = None,
        requested_by: str = "assistant",
        reason: str | None = None,
        ttl_hours: int = 24,
    ) -> ApprovalRequestRecord:
        """Create or reuse a pending approval bound to exact tool_name and payload_hash."""
        self._ensure_ready()
        safe_payload = redact_sensitive_value(normalized_args)
        now = datetime.now(UTC)

        with self._db.session_scope() as session:
            existing = session.scalar(
                select(ApprovalRequest)
                .where(
                    ApprovalRequest.tool_name == tool_name,
                    ApprovalRequest.payload_hash == payload_hash,
                    ApprovalRequest.status == "pending",
                )
                .order_by(ApprovalRequest.created_at.desc())
                .limit(1)
            )
            if existing is not None:
                exp = _as_utc(existing.expires_at)
                if exp is None or exp > now:
                    return _to_approval_record(existing)
                existing.status = "expired"

            row = ApprovalRequest(
                tool_name=tool_name,
                permission_class=permission_class,
                payload_json=safe_payload if isinstance(safe_payload, dict) else {},
                payload_hash=payload_hash,
                status="pending",
                request_id=request_id,
                graph_thread_id=graph_thread_id,
                requested_by=requested_by,
                reason=reason,
                expires_at=now + timedelta(hours=ttl_hours),
                created_at=now,
                updated_at=now,
            )
            session.add(row)
            session.flush()
            self._audit.record(
                session,
                event_type="approval.created",
                status="pending",
                tool_name=tool_name,
                request_id=request_id,
                graph_thread_id=graph_thread_id,
                summary=f"Created pending approval for '{tool_name}' ({permission_class}).",
                details={"approval_id": str(row.id), "payload_hash": payload_hash},
            )
            return _to_approval_record(row)

    def verify_approval(
        self,
        *,
        approval_id: UUID,
        tool_name: str,
        payload_hash: str,
    ) -> ApprovalVerificationResult:
        """Verify approval exists, is approved, unexpired, and matches exact payload hash."""
        self._ensure_ready()
        now = datetime.now(UTC)
        with self._db.session_scope() as session:
            row = session.get(ApprovalRequest, approval_id)
            if row is None:
                return ApprovalVerificationResult(
                    valid=False,
                    code="approval_not_found",
                    reason=f"Approval '{approval_id}' does not exist.",
                )
            if row.tool_name != tool_name:
                return ApprovalVerificationResult(
                    valid=False,
                    code="approval_tool_mismatch",
                    reason="Approval belongs to a different tool.",
                    approval_status=row.status,
                )
            if row.payload_hash != payload_hash:
                return ApprovalVerificationResult(
                    valid=False,
                    code="approval_payload_mismatch",
                    reason=(
                        "Approval payload hash does not match current arguments; "
                        "re-approval is required."
                    ),
                    approval_status=row.status,
                )
            exp = _as_utc(row.expires_at)
            if exp is not None and exp <= now and row.status in ("pending", "approved"):
                row.status = "expired"
                return ApprovalVerificationResult(
                    valid=False,
                    code="approval_expired",
                    reason="Approval has expired and can no longer be executed.",
                    approval_status="expired",
                )
            if row.status != "approved":
                return ApprovalVerificationResult(
                    valid=False,
                    code="approval_not_approved",
                    reason=f"Approval status is '{row.status}', expected 'approved'.",
                    approval_status=row.status,
                )
            return ApprovalVerificationResult(
                valid=True,
                code="approval_verified",
                reason="Payload-hash bound user approval verified.",
                approval_status=row.status,
            )

    def consume_approval(self, approval_id: UUID) -> None:
        """Mark a verified approval as consumed after executing the protected action."""
        self._ensure_ready()
        with self._db.session_scope() as session:
            row = session.get(ApprovalRequest, approval_id)
            if row is not None and row.status == "approved":
                row.status = "consumed"
                row.updated_at = datetime.now(UTC)

    def _decide(
        self,
        *,
        approval_id: UUID,
        decision: Literal["approved", "rejected"],
        note: str | None = None,
    ) -> ApprovalRequestRecord:
        self._ensure_ready()
        now = datetime.now(UTC)
        try:
            with self._db.session_scope() as session:
                row = session.get(ApprovalRequest, approval_id)
                if row is None:
                    raise AtlasAPIError(
                        code="approval_not_found",
                        message=f"Approval '{approval_id}' was not found.",
                        status_code=status.HTTP_404_NOT_FOUND,
                    )
                exp = _as_utc(row.expires_at)
                if exp is not None and exp <= now and row.status == "pending":
                    row.status = "expired"
                    raise AtlasAPIError(
                        code="approval_expired",
                        message="Approval has already expired.",
                        status_code=status.HTTP_409_CONFLICT,
                    )
                if row.status != "pending":
                    raise AtlasAPIError(
                        code="approval_already_decided",
                        message=f"Approval cannot transition from '{row.status}' to '{decision}'.",
                        status_code=status.HTTP_409_CONFLICT,
                    )
                row.status = decision
                row.decision_note = note
                row.decided_at = now
                row.updated_at = now
                self._audit.record(
                    session,
                    event_type=f"approval.{decision}",
                    status=decision,
                    tool_name=row.tool_name,
                    request_id=row.request_id,
                    graph_thread_id=row.graph_thread_id,
                    summary=f"User {decision} approval '{row.id}' for '{row.tool_name}'.",
                    details={"approval_id": str(row.id), "payload_hash": row.payload_hash},
                )
                return _to_approval_record(row)
        except AtlasAPIError:
            raise
        except SQLAlchemyError as exc:
            raise DatabaseUnavailableError("Failed to update approval record.") from exc

    def approve(self, approval_id: UUID, *, note: str | None = None) -> ApprovalRequestRecord:
        return self._decide(approval_id=approval_id, decision="approved", note=note)

    def reject(self, approval_id: UUID, *, note: str | None = None) -> ApprovalRequestRecord:
        return self._decide(approval_id=approval_id, decision="rejected", note=note)

    def list_approvals(
        self,
        *,
        status_filter: str | None = None,
        limit: int = 30,
        offset: int = 0,
    ) -> ApprovalListResponse:
        self._ensure_ready()
        with self._db.session_scope() as session:
            filters = []
            if status_filter:
                filters.append(ApprovalRequest.status == status_filter)
            total = int(
                session.scalar(select(func.count(ApprovalRequest.id)).where(*filters)) or 0
            )
            rows = list(
                session.scalars(
                    select(ApprovalRequest)
                    .where(*filters)
                    .order_by(ApprovalRequest.created_at.desc())
                    .limit(limit)
                    .offset(offset)
                ).all()
            )
            items = [_to_approval_record(r) for r in rows]
            return ApprovalListResponse(
                items=items,
                total=total,
                limit=limit,
                offset=offset,
                has_more=(offset + len(items)) < total,
            )

    def list_audit_events(self, *, limit: int = 40, offset: int = 0) -> AuditListResponse:
        self._ensure_ready()
        with self._db.session_scope() as session:
            total = int(session.scalar(select(func.count(AuditEvent.id))) or 0)
            rows = list(
                session.scalars(
                    select(AuditEvent)
                    .order_by(AuditEvent.created_at.desc())
                    .limit(limit)
                    .offset(offset)
                ).all()
            )
            items = [_to_audit_record(r) for r in rows]
            return AuditListResponse(
                items=items,
                total=total,
                limit=limit,
                offset=offset,
                has_more=(offset + len(items)) < total,
            )
