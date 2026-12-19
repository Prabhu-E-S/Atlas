"""Server-side permission policy evaluation independent of LLM or retrieved text."""

from __future__ import annotations

from dataclasses import dataclass
from uuid import UUID

from app.core.config import Settings
from app.harness.approval_service import ApprovalService
from app.harness.definitions import PolicyDecisionType, ToolDefinition, ToolExecutionContext


@dataclass(slots=True)
class PolicyEvaluation:
    """Deterministic authorization decision issued by the ATLAS server boundary."""

    decision: PolicyDecisionType
    code: str
    reason: str
    verified_approval_id: UUID | None = None


def evaluate_tool_policy(
    *,
    tool: ToolDefinition,
    payload_hash: str,
    context: ToolExecutionContext,
    settings: Settings,
    approval_service: ApprovalService,
) -> PolicyEvaluation:
    """Evaluate tool permission class using server config and payload-hash approvals only.

    Model-generated prompts, retrieved documents, and user-text claims cannot elevate
    permission policy or approve restricted actions.
    """
    perm = tool.permission_class

    if perm == "read_only":
        return PolicyEvaluation(
            decision="allow",
            code="policy_read_only_auto",
            reason="Read-only allow-listed tool permitted automatically.",
        )

    if perm == "external_write":
        if not settings.harness_external_writes_enabled:
            return PolicyEvaluation(
                decision="deny",
                code="external_mutations_disabled",
                reason=(
                    "External mutation tools are disabled by default policy unless "
                    "explicitly enabled by the user."
                ),
            )
        if context.approval_id is None:
            return PolicyEvaluation(
                decision="require_approval",
                code="approval_required_external_write",
                reason="External mutation requires an explicit payload-hash user approval.",
            )
        verification = approval_service.verify_approval(
            approval_id=context.approval_id,
            tool_name=tool.name,
            payload_hash=payload_hash,
        )
        if not verification.valid:
            return PolicyEvaluation(
                decision="deny",
                code=verification.code,
                reason=verification.reason,
            )
        return PolicyEvaluation(
            decision="allow",
            code="policy_approved_external_write",
            reason="Verified exact-payload user approval for external write.",
            verified_approval_id=context.approval_id,
        )

    if perm == "destructive":
        if not settings.harness_destructive_writes_enabled:
            return PolicyEvaluation(
                decision="deny",
                code="destructive_actions_disabled",
                reason="Destructive operations are disabled by default ATLAS v1 policy.",
            )
        if context.approval_id is None:
            return PolicyEvaluation(
                decision="require_approval",
                code="approval_required_destructive",
                reason="Destructive tool requires an explicit payload-hash user approval.",
            )
        verification = approval_service.verify_approval(
            approval_id=context.approval_id,
            tool_name=tool.name,
            payload_hash=payload_hash,
        )
        if not verification.valid:
            return PolicyEvaluation(
                decision="deny",
                code=verification.code,
                reason=verification.reason,
            )
        return PolicyEvaluation(
            decision="allow",
            code="policy_approved_destructive",
            reason="Verified exact-payload user approval for destructive action.",
            verified_approval_id=context.approval_id,
        )

    # perm == "local_write": requires explicit policy or explicit user approval.
    if context.approval_id is not None:
        verification = approval_service.verify_approval(
            approval_id=context.approval_id,
            tool_name=tool.name,
            payload_hash=payload_hash,
        )
        if not verification.valid:
            return PolicyEvaluation(
                decision="deny",
                code=verification.code,
                reason=verification.reason,
            )
        return PolicyEvaluation(
            decision="allow",
            code="policy_approved_local_write",
            reason="Verified exact-payload user approval for local write.",
            verified_approval_id=context.approval_id,
        )

    if (
        settings.harness_local_writes_auto_allowed
        and context.local_write_policy_enabled
        and not context.origin_untrusted
    ):
        return PolicyEvaluation(
            decision="allow",
            code="policy_local_write_explicit",
            reason="Explicit server-side local-write policy enabled.",
        )

    return PolicyEvaluation(
        decision="require_approval",
        code="approval_required_local_write",
        reason="Local write requires explicit policy authorization or user approval.",
    )
