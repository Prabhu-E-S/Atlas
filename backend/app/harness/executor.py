"""Controlled tool execution engine enforcing validation, budgets, retries, and audits."""

from __future__ import annotations

import asyncio
import inspect
import json
import time
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

from pydantic import ValidationError

from app.core.config import Settings
from app.core.errors import AtlasAPIError
from app.database.engine import DatabaseManager
from app.database.models.runtime import ToolExecution
from app.harness.approval_service import ApprovalService, compute_payload_hash
from app.harness.audit import AuditRecorder, redact_sensitive_value
from app.harness.definitions import (
    ExecutionBudget,
    ToolExecutionContext,
    ToolHandlerResult,
    ToolResult,
)
from app.harness.policy import evaluate_tool_policy
from app.harness.registry import ToolRegistry


class RunBudgetTracker:
    """Tracks per-run tool calls and total elapsed runtime across an execution run."""

    def __init__(self, budget: ExecutionBudget | None = None) -> None:
        self.budget = budget or ExecutionBudget()
        self.calls_used = 0
        self.started_monotonic = time.perf_counter()

    def check_and_consume_call(self) -> tuple[bool, str | None]:
        elapsed = time.perf_counter() - self.started_monotonic
        if elapsed > self.budget.max_run_runtime_seconds:
            return False, "run_runtime_budget_exceeded"
        if self.calls_used >= self.budget.max_calls_per_run:
            return False, "run_call_budget_exceeded"
        self.calls_used += 1
        return True, None


def _truncate_output_data(
    data: dict[str, Any], *, max_chars: int
) -> tuple[dict[str, Any], int, bool]:
    """Ensure serialized tool data respects max_chars without breaking JSON structure."""
    encoded = json.dumps(data, ensure_ascii=False, default=str)
    if len(encoded) <= max_chars:
        return data, len(encoded), False

    budget = max(64, max_chars - 64)
    clipped: dict[str, Any] = {}
    used = 0
    for key, val in data.items():
        if isinstance(val, str):
            remaining = max(24, budget - used)
            if len(val) > remaining:
                val_out: Any = f"{val[: max(0, remaining - 3)]}..."
            else:
                val_out = val
        elif isinstance(val, list):
            val_out = val[:10]
        else:
            val_out = val
        piece_len = len(json.dumps({key: val_out}, ensure_ascii=False, default=str))
        if used + piece_len > budget and clipped:
            break
        clipped[key] = val_out
        used += piece_len

    clipped["_truncated"] = True
    final_encoded = json.dumps(clipped, ensure_ascii=False, default=str)
    if len(final_encoded) > max_chars:
        minimal = {
            "_truncated": True,
            "summary": final_encoded[: max(32, max_chars - 48)],
        }
        return minimal, len(json.dumps(minimal)), True
    return clipped, len(final_encoded), True


class ToolExecutionService:
    """Non-bypassable boundary coordinating schemas, policies, budgets, retries, and audits."""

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
        self._audit = AuditRecorder()

    def _audit_unregistered_attempt(
        self,
        *,
        execution_id: UUID,
        tool_name: str,
        payload_hash: str,
        context: ToolExecutionContext,
        error_code: str,
        redacted_args: dict[str, Any],
    ) -> None:
        now = datetime.now(UTC)
        with self._db.session_scope() as session:
            exe = ToolExecution(
                id=execution_id,
                request_id=context.request_id,
                run_id=context.run_id,
                graph_thread_id=context.graph_thread_id,
                tool_name=tool_name[:128],
                permission_class="external_write",
                policy_decision="deny",
                status="denied",
                payload_hash=payload_hash,
                redacted_args=redacted_args,
                attempts=0,
                error_code=error_code,
                started_at=now,
                completed_at=now,
            )
            session.add(exe)
            session.flush()
            self._audit.record(
                session,
                execution_id=execution_id,
                request_id=context.request_id,
                graph_thread_id=context.graph_thread_id,
                event_type="tool.denied",
                tool_name=tool_name[:128],
                status="denied",
                policy_decision="deny",
                summary=f"Denied tool '{tool_name}': {error_code}.",
                details={"error_code": error_code, "args": redacted_args},
            )

    async def execute(
        self,
        *,
        tool_name: str,
        raw_args: dict[str, Any] | None,
        context: ToolExecutionContext,
        budget_tracker: RunBudgetTracker | None = None,
    ) -> ToolResult:
        """Validate, authorize, execute with budgets/retries, audit, and return ToolResult."""
        tracker = budget_tracker or RunBudgetTracker(
            ExecutionBudget(
                max_calls_per_run=self._settings.harness_max_calls_per_run,
                max_run_runtime_seconds=self._settings.harness_max_run_runtime_seconds,
            )
        )
        execution_id = uuid4()
        candidate_args = raw_args if isinstance(raw_args, dict) else {}
        redacted_raw = redact_sensitive_value(candidate_args)
        safe_redacted = redacted_raw if isinstance(redacted_raw, dict) else {}

        # 1. Allow-list lookup (never import/construct tools dynamically)
        tool = self._registry.get(tool_name)
        if tool is None:
            raw_hash = compute_payload_hash(tool_name, candidate_args)
            self._audit_unregistered_attempt(
                execution_id=execution_id,
                tool_name=tool_name,
                payload_hash=raw_hash,
                context=context,
                error_code="unknown_tool",
                redacted_args=safe_redacted,
            )
            return ToolResult(
                status="denied",
                data={"detail": f"Tool '{tool_name}' is not in the allow-listed registry."},
                error_code="unknown_tool",
                execution_id=execution_id,
                payload_hash=raw_hash,
            )

        # 2. Strict Pydantic schema validation
        try:
            validated_model = tool.input_schema.model_validate(candidate_args)
        except ValidationError as exc:
            bad_hash = compute_payload_hash(tool.name, candidate_args)
            self._audit_unregistered_attempt(
                execution_id=execution_id,
                tool_name=tool.name,
                payload_hash=bad_hash,
                context=context,
                error_code="invalid_arguments",
                redacted_args=safe_redacted,
            )
            return ToolResult(
                status="denied",
                data={
                    "detail": (
                        f"Invalid arguments for '{tool.name}': "
                        f"{exc.error_count()} validation error(s)."
                    )
                },
                error_code="invalid_arguments",
                execution_id=execution_id,
                payload_hash=bad_hash,
            )

        normalized_args = validated_model.model_dump(mode="json")
        payload_hash = compute_payload_hash(tool.name, normalized_args)
        redacted_norm = redact_sensitive_value(normalized_args)
        safe_norm = redacted_norm if isinstance(redacted_norm, dict) else {}

        # 3. Run budget enforcement
        budget_ok, budget_err = tracker.check_and_consume_call()
        if not budget_ok:
            self._audit_unregistered_attempt(
                execution_id=execution_id,
                tool_name=tool.name,
                payload_hash=payload_hash,
                context=context,
                error_code=budget_err or "budget_exceeded",
                redacted_args=safe_norm,
            )
            return ToolResult(
                status="denied",
                data={"detail": f"Execution halted by harness budget ({budget_err})."},
                error_code=budget_err,
                execution_id=execution_id,
                payload_hash=payload_hash,
            )

        # 4. Server-side permission & payload-hash approval policy
        policy = evaluate_tool_policy(
            tool=tool,
            payload_hash=payload_hash,
            context=context,
            settings=self._settings,
            approval_service=self._approvals,
        )

        # Record pre-execution ledger & audit event before deciding or running
        with self._db.session_scope() as session:
            exe = ToolExecution(
                id=execution_id,
                request_id=context.request_id,
                run_id=context.run_id,
                graph_thread_id=context.graph_thread_id,
                tool_name=tool.name,
                permission_class=tool.permission_class,
                policy_decision=policy.decision,
                status="running" if policy.decision == "allow" else (
                    "approval_required" if policy.decision == "require_approval" else "denied"
                ),
                payload_hash=payload_hash,
                redacted_args=safe_norm,
                approval_id=policy.verified_approval_id,
                attempts=0,
                started_at=datetime.now(UTC),
            )
            session.add(exe)
            session.flush()
            self._audit.record(
                session,
                execution_id=execution_id,
                request_id=context.request_id,
                graph_thread_id=context.graph_thread_id,
                event_type="tool.attempt",
                tool_name=tool.name,
                status=exe.status,
                policy_decision=policy.decision,
                summary=f"Attempt '{tool.name}' ({tool.permission_class}) -> {policy.decision}.",
                details={"payload_hash": payload_hash, "args": safe_norm, "code": policy.code},
            )

        if policy.decision == "deny":
            now = datetime.now(UTC)
            with self._db.session_scope() as session:
                exe = session.get(ToolExecution, execution_id)
                if exe is not None:
                    exe.status = "denied"
                    exe.error_code = policy.code
                    exe.completed_at = now
                self._audit.record(
                    session,
                    execution_id=execution_id,
                    request_id=context.request_id,
                    graph_thread_id=context.graph_thread_id,
                    event_type="tool.denied",
                    tool_name=tool.name,
                    status="denied",
                    policy_decision="deny",
                    summary=f"Denied '{tool.name}': {policy.code}.",
                    details={"code": policy.code, "reason": policy.reason},
                )
            return ToolResult(
                status="denied",
                data={"detail": policy.reason},
                error_code=policy.code,
                execution_id=execution_id,
                payload_hash=payload_hash,
            )

        if policy.decision == "require_approval":
            approval = self._approvals.create_pending_approval(
                tool_name=tool.name,
                permission_class=tool.permission_class,
                normalized_args=normalized_args,
                payload_hash=payload_hash,
                request_id=context.request_id,
                graph_thread_id=context.graph_thread_id,
                requested_by=context.actor,
                reason=context.reason or policy.reason,
            )
            now = datetime.now(UTC)
            with self._db.session_scope() as session:
                exe = session.get(ToolExecution, execution_id)
                if exe is not None:
                    exe.status = "approval_required"
                    exe.approval_id = approval.id
                    exe.error_code = policy.code
                    exe.completed_at = now
                self._audit.record(
                    session,
                    execution_id=execution_id,
                    request_id=context.request_id,
                    graph_thread_id=context.graph_thread_id,
                    event_type="tool.approval_required",
                    tool_name=tool.name,
                    status="approval_required",
                    policy_decision="require_approval",
                    summary=f"Approval '{approval.id}' required before '{tool.name}' can execute.",
                    details={"approval_id": str(approval.id), "payload_hash": payload_hash},
                )
            return ToolResult(
                status="approval_required",
                data={"detail": policy.reason, "approval_id": str(approval.id)},
                error_code=policy.code,
                execution_id=execution_id,
                payload_hash=payload_hash,
                approval_id=approval.id,
            )

        # 5. Execute allowed handler with strict timeout and idempotent-read-only retries
        allow_retries = tool.idempotent and tool.permission_class == "read_only"
        max_attempts = (1 + tracker.budget.max_idempotent_retries) if allow_retries else 1

        started = time.perf_counter()
        attempts = 0
        final_status: str = "error"
        final_error_code: str | None = None
        handler_result: ToolHandlerResult | None = None

        while attempts < max_attempts:
            attempts += 1
            try:
                if inspect.iscoroutinefunction(tool.handler):
                    handler_result = await asyncio.wait_for(
                        tool.handler(validated_model, context),
                        timeout=tool.timeout_seconds,
                    )
                else:
                    handler_result = await asyncio.wait_for(
                        asyncio.to_thread(tool.handler, validated_model, context),
                        timeout=tool.timeout_seconds,
                    )
                    if inspect.isawaitable(handler_result):
                        handler_result = await asyncio.wait_for(
                            handler_result,
                            timeout=tool.timeout_seconds,
                        )
                final_status = "success"
                final_error_code = None
                break
            except TimeoutError:
                final_status = "timeout"
                final_error_code = "tool_timeout"
            except AtlasAPIError as exc:
                final_status = "denied" if exc.status_code == 403 else "error"
                final_error_code = exc.code
                break
            except Exception:
                final_status = "error"
                final_error_code = "tool_execution_error"

            if not allow_retries:
                break

        duration_ms = max(1, round((time.perf_counter() - started) * 1000))
        completed_at = datetime.now(UTC)

        if final_status == "success" and handler_result is not None:
            char_cap = min(tool.max_output_chars, tracker.budget.max_output_bytes)
            bounded_data, out_chars, was_truncated = _truncate_output_data(
                handler_result.data, max_chars=char_cap
            )
            if policy.verified_approval_id is not None:
                self._approvals.consume_approval(policy.verified_approval_id)

            with self._db.session_scope() as session:
                exe = session.get(ToolExecution, execution_id)
                if exe is not None:
                    exe.status = "success"
                    exe.attempts = attempts
                    exe.duration_ms = duration_ms
                    exe.output_chars = out_chars
                    exe.truncated = was_truncated
                    exe.source_refs = handler_result.source_refs
                    exe.completed_at = completed_at
                self._audit.record(
                    session,
                    execution_id=execution_id,
                    request_id=context.request_id,
                    graph_thread_id=context.graph_thread_id,
                    event_type="tool.completed",
                    tool_name=tool.name,
                    status="success",
                    policy_decision="allow",
                    summary=(
                        f"Executed '{tool.name}' cleanly in {attempts} attempt(s) "
                        f"({duration_ms}ms)."
                    ),
                    details={
                        "attempts": attempts,
                        "duration_ms": duration_ms,
                        "truncated": was_truncated,
                    },
                )

            return ToolResult(
                status="success",
                data=bounded_data,
                error_code=None,
                source_refs=handler_result.source_refs,
                execution_id=execution_id,
                payload_hash=payload_hash,
                approval_id=policy.verified_approval_id,
                truncated=was_truncated,
            )

        # Failed or timed out
        with self._db.session_scope() as session:
            exe = session.get(ToolExecution, execution_id)
            if exe is not None:
                exe.status = final_status
                exe.attempts = attempts
                exe.error_code = final_error_code
                exe.duration_ms = duration_ms
                exe.completed_at = completed_at
            self._audit.record(
                session,
                execution_id=execution_id,
                request_id=context.request_id,
                graph_thread_id=context.graph_thread_id,
                event_type="tool.failed",
                tool_name=tool.name,
                status=final_status,
                policy_decision="allow",
                summary=(
                    f"Tool '{tool.name}' finished with {final_status} "
                    f"({final_error_code}) after {attempts} attempt(s)."
                ),
                details={
                    "attempts": attempts,
                    "error_code": final_error_code,
                    "duration_ms": duration_ms,
                },
            )

        return ToolResult(
            status="denied" if final_status == "denied" else "error",
            data={"detail": f"Tool execution {final_status} ({final_error_code})."},
            error_code=final_error_code,
            execution_id=execution_id,
            payload_hash=payload_hash,
            approval_id=policy.verified_approval_id,
        )
