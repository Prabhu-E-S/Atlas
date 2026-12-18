"""Add Phase 11 proposed_tasks table and CalendarEvent sync metadata columns.

Revision ID: 0008_google_integration
Revises: 0007_github_integration
Create Date: 2026-12-18
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0008_google_integration"
down_revision: str | Sequence[str] | None = "0007_github_integration"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("calendar_events", sa.Column("location", sa.String(length=300), nullable=True))
    op.add_column("calendar_events", sa.Column("html_url", sa.String(length=1024), nullable=True))
    op.add_column(
        "calendar_events",
        sa.Column("recurrence_rule", sa.String(length=500), nullable=True),
    )
    op.add_column(
        "calendar_events",
        sa.Column("status", sa.String(length=32), nullable=False, server_default="confirmed"),
    )

    op.create_table(
        "proposed_tasks",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("source_record_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("message_external_id", sa.String(length=255), nullable=False),
        sa.Column("subject", sa.String(length=300), nullable=False),
        sa.Column("proposed_title", sa.String(length=300), nullable=False),
        sa.Column("proposed_description", sa.Text(), nullable=True),
        sa.Column("suggested_due_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("suggested_priority", sa.String(length=32), nullable=False),
        sa.Column("suggested_project_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("match_reason", sa.Text(), nullable=True),
        sa.Column("confidence", sa.Float(), nullable=False),
        sa.Column("extraction_method", sa.String(length=32), nullable=False),
        sa.Column("evidence_excerpt", sa.Text(), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("confirmed_task_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "status IN ('pending', 'confirmed', 'dismissed')",
            name=op.f("ck_proposed_tasks_status_valid"),
        ),
        sa.CheckConstraint(
            "suggested_priority IN ('low', 'medium', 'high', 'urgent')",
            name=op.f("ck_proposed_tasks_priority_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["confirmed_task_id"],
            ["tasks.id"],
            name=op.f("fk_proposed_tasks_confirmed_task_id_tasks"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["source_record_id"],
            ["source_records.id"],
            name=op.f("fk_proposed_tasks_source_record_id_source_records"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["suggested_project_id"],
            ["projects.id"],
            name=op.f("fk_proposed_tasks_suggested_project_id_projects"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_proposed_tasks")),
    )
    op.create_index(
        "ix_proposed_tasks_status_created",
        "proposed_tasks",
        ["status", "created_at"],
        unique=False,
    )
    op.create_index(
        "ix_proposed_tasks_source",
        "proposed_tasks",
        ["source_record_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_proposed_tasks_source", table_name="proposed_tasks")
    op.drop_index("ix_proposed_tasks_status_created", table_name="proposed_tasks")
    op.drop_table("proposed_tasks")

    with op.batch_alter_table("calendar_events") as batch_op:
        batch_op.drop_column("status")
        batch_op.drop_column("recurrence_rule")
        batch_op.drop_column("html_url")
        batch_op.drop_column("location")
