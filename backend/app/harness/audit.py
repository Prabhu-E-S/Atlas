"""Redaction helpers and database audit event recording for the ATLAS harness."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from app.database.models.runtime import AuditEvent

_SECRET_KEY_MARKERS = (
    "token",
    "secret",
    "password",
    "passwd",
    "api_key",
    "apikey",
    "authorization",
    "cookie",
    "credential",
    "private_key",
    "bearer",
)

_CLIP_CONTENT_KEYS = frozenset({"content", "body", "message", "raw_text", "email_body"})


def redact_sensitive_value(value: Any, *, key_hint: str = "", max_str_len: int = 180) -> Any:
    """Recursively mask credentials and truncate verbose bodies before persisting logs."""
    lowered = key_hint.lower()
    if any(marker in lowered for marker in _SECRET_KEY_MARKERS):
        return "[REDACTED]"

    if isinstance(value, dict):
        return {
            str(k): redact_sensitive_value(v, key_hint=str(k), max_str_len=max_str_len)
            for k, v in value.items()
        }
    if isinstance(value, list):
        return [
            redact_sensitive_value(item, key_hint=key_hint, max_str_len=max_str_len)
            for item in value[:25]
        ]
    if isinstance(value, str):
        stripped = " ".join(value.split())
        if "bearer " in stripped.lower():
            return "[REDACTED]"
        limit = 80 if lowered in _CLIP_CONTENT_KEYS else max_str_len
        if len(stripped) > limit:
            return f"{stripped[: limit - 3]}...[clipped {len(stripped)} chars]"
        return stripped
    return value


class AuditRecorder:
    """Writes redacted audit trail records into the runtime database."""

    def record(
        self,
        session: Session,
        *,
        event_type: str,
        status: str,
        summary: str,
        execution_id: UUID | None = None,
        request_id: str | None = None,
        graph_thread_id: str | None = None,
        tool_name: str | None = None,
        policy_decision: str | None = None,
        details: dict[str, Any] | None = None,
    ) -> AuditEvent:
        """Persist a redacted audit event inside an active SQLAlchemy session."""
        safe_details = (
            redact_sensitive_value(details)
            if details is not None
            else None
        )
        safe_summary = str(redact_sensitive_value(summary, max_str_len=300))
        ev = AuditEvent(
            execution_id=execution_id,
            request_id=request_id,
            graph_thread_id=graph_thread_id,
            event_type=event_type,
            tool_name=tool_name,
            status=status,
            policy_decision=policy_decision,
            summary=safe_summary,
            details_json=safe_details,
            created_at=datetime.now(UTC),
        )
        session.add(ev)
        session.flush()
        return ev
