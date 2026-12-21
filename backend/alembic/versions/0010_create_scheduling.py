"""Create Phase 13 scheduled_jobs, job_runs, and scheduler_leases tables.

Revision ID: 0010_scheduling
Revises: 0009_action_plans
Create Date: 2026-12-20
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0010_scheduling"
down_revision: str | Sequence[str] | None = "0009_action_plans"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "scheduled_jobs",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("job_key", sa.String(length=128), nullable=False),
        sa.Column("job_type", sa.String(length=64), nullable=False),
        sa.Column("schedule_expression", sa.String(length=64), nullable=False),
        sa.Column("timezone", sa.String(length=64), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("configuration", sa.JSON(), nullable=True),
        sa.Column("last_run_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("next_run_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "job_type IN ('github_sync', 'gmail_sync', 'calendar_sync', "
            "'daily_briefing', 'weekly_review', 'deadline_scan', 'integration_health_check')",
            name=op.f("ck_scheduled_jobs_job_type_valid"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_scheduled_jobs")),
        sa.UniqueConstraint("job_key", name=op.f("uq_scheduled_jobs_job_key")),
    )
    op.create_index("ix_scheduled_jobs_enabled", "scheduled_jobs", ["enabled"])

    op.create_table(
        "job_runs",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("job_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("run_key", sa.String(length=255), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("result", sa.JSON(), nullable=True),
        sa.Column("attempt_count", sa.Integer(), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("duration_ms", sa.Integer(), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("next_attempt_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "status IN ('pending', 'running', 'success', 'error', 'skipped', 'cancelled')",
            name=op.f("ck_job_runs_status_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["job_id"],
            ["scheduled_jobs.id"],
            name=op.f("fk_job_runs_job_id_scheduled_jobs"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_job_runs")),
        sa.UniqueConstraint("run_key", name=op.f("uq_job_runs_run_key")),
    )

    op.create_table(
        "scheduler_leases",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("lease_token", sa.String(length=128), nullable=False),
        sa.Column("owner", sa.String(length=64), nullable=False),
        sa.Column("acquired_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("released_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_scheduler_leases")),
        sa.UniqueConstraint("lease_token", name=op.f("uq_scheduler_leases_lease_token")),
    )


def downgrade() -> None:
    op.drop_table("job_runs")
    op.drop_table("scheduler_leases")
    op.drop_index("ix_scheduled_jobs_enabled", table_name="scheduled_jobs")
    op.drop_table("scheduled_jobs")
