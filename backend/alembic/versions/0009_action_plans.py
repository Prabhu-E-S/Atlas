"""Create Phase 12 action_plans, action_steps, and local_action_artifacts tables.

Revision ID: 0009_action_plans
Revises: 0008_google_integration
Create Date: 2026-12-19
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0009_action_plans"
down_revision: str | Sequence[str] | None = "0008_google_integration"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "action_plans",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("title", sa.String(length=300), nullable=False),
        sa.Column("user_request", sa.Text(), nullable=False),
        sa.Column("summary", sa.Text(), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("source_context_refs", sa.JSON(), nullable=True),
        sa.Column("untrusted_input_present", sa.Boolean(), nullable=False),
        sa.Column("project_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("cancellation_reason", sa.Text(), nullable=True),
        sa.Column("rollback_warning", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("cancelled_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "status IN ('draft', 'awaiting_approval', 'ready', 'running', 'completed', "
            "'partial', 'failed', 'cancelled', 'outcome_unknown')",
            name=op.f("ck_action_plans_status_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["projects.id"],
            name=op.f("fk_action_plans_project_id_projects"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_action_plans")),
    )
    op.create_index(
        "ix_action_plans_status_created",
        "action_plans",
        ["status", "created_at"],
        unique=False,
    )

    op.create_table(
        "action_steps",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("plan_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("step_index", sa.Integer(), nullable=False),
        sa.Column("action_type", sa.String(length=64), nullable=False),
        sa.Column("tool_name", sa.String(length=128), nullable=False),
        sa.Column("target", sa.String(length=255), nullable=False),
        sa.Column("arguments_json", sa.JSON(), nullable=False),
        sa.Column("payload_hash", sa.String(length=128), nullable=False),
        sa.Column("risk_class", sa.String(length=32), nullable=False),
        sa.Column("prerequisites_json", sa.JSON(), nullable=True),
        sa.Column("expected_effects", sa.Text(), nullable=False),
        sa.Column("idempotency_key", sa.String(length=128), nullable=False),
        sa.Column("account_label", sa.String(length=200), nullable=True),
        sa.Column("reversible", sa.Boolean(), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("approval_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("execution_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("result_summary", sa.Text(), nullable=True),
        sa.Column("result_data_json", sa.JSON(), nullable=True),
        sa.Column("error_code", sa.String(length=64), nullable=True),
        sa.Column("evidence_refs", sa.JSON(), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "risk_class IN ('read_only', 'local_reversible', 'external_write', 'destructive')",
            name=op.f("ck_action_steps_risk_class_valid"),
        ),
        sa.CheckConstraint(
            "status IN ('pending', 'awaiting_approval', 'approved', 'rejected', 'running', "
            "'completed', 'failed', 'cancelled', 'outcome_unknown', 'reconciled')",
            name=op.f("ck_action_steps_status_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["approval_id"],
            ["approvals.id"],
            name=op.f("fk_action_steps_approval_id_approvals"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["execution_id"],
            ["tool_executions.id"],
            name=op.f("fk_action_steps_execution_id_tool_executions"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["plan_id"],
            ["action_plans.id"],
            name=op.f("fk_action_steps_plan_id_action_plans"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_action_steps")),
        sa.UniqueConstraint("idempotency_key", name=op.f("uq_action_steps_idempotency_key")),
        sa.UniqueConstraint("plan_id", "step_index", name=op.f("uq_action_steps_plan_step_index")),
    )
    op.create_index("ix_action_steps_plan_idx", "action_steps", ["plan_id", "step_index"])
    op.create_index("ix_action_steps_status", "action_steps", ["status", "updated_at"])

    op.create_table(
        "local_action_artifacts",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("artifact_type", sa.String(length=32), nullable=False),
        sa.Column("title", sa.String(length=300), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("recipient", sa.String(length=320), nullable=True),
        sa.Column("channel", sa.String(length=64), nullable=True),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("project_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("task_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("source_record_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("idempotency_key", sa.String(length=128), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "artifact_type IN ('local_note', 'unsent_draft')",
            name=op.f("ck_local_action_artifacts_artifact_type_valid"),
        ),
        sa.CheckConstraint(
            "status IN ('saved', 'unsent_review', 'discarded')",
            name=op.f("ck_local_action_artifacts_status_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["projects.id"],
            name=op.f("fk_local_action_artifacts_project_id_projects"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["source_record_id"],
            ["source_records.id"],
            name=op.f("fk_local_action_artifacts_source_record_id_source_records"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["task_id"],
            ["tasks.id"],
            name=op.f("fk_local_action_artifacts_task_id_tasks"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_local_action_artifacts")),
        sa.UniqueConstraint(
            "idempotency_key",
            name=op.f("uq_local_action_artifacts_idempotency_key"),
        ),
    )
    op.create_index(
        "ix_local_artifacts_type_created",
        "local_action_artifacts",
        ["artifact_type", "created_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_local_artifacts_type_created", table_name="local_action_artifacts")
    op.drop_table("local_action_artifacts")
    op.drop_index("ix_action_steps_status", table_name="action_steps")
    op.drop_index("ix_action_steps_plan_idx", table_name="action_steps")
    op.drop_table("action_steps")
    op.drop_index("ix_action_plans_status_created", table_name="action_plans")
    op.drop_table("action_plans")
