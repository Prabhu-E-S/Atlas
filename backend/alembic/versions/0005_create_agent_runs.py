"""Create agent_runs workflow table for LangGraph orchestration.

Revision ID: 0005_langgraph_workflows
Revises: 0004_agent_harness
Create Date: 2026-12-17
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0005_langgraph_workflows"
down_revision: str | Sequence[str] | None = "0004_agent_harness"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "agent_runs",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("request_id", sa.String(length=64), nullable=False),
        sa.Column("conversation_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("graph_thread_id", sa.String(length=128), nullable=False),
        sa.Column("user_request", sa.Text(), nullable=False),
        sa.Column("intent", sa.String(length=64), nullable=True),
        sa.Column("selected_agent", sa.String(length=64), nullable=True),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("pending_approval_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("plan_summary", sa.JSON(), nullable=True),
        sa.Column("workflow_events", sa.JSON(), nullable=True),
        sa.Column("final_response", sa.Text(), nullable=True),
        sa.Column("error_code", sa.String(length=64), nullable=True),
        sa.Column("step_count", sa.Integer(), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "status IN ('running', 'paused_approval', 'completed', 'failed', 'rejected')",
            name=op.f("ck_agent_runs_status_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["conversation_id"],
            ["conversations.id"],
            name=op.f("fk_agent_runs_conversation_id_conversations"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["pending_approval_id"],
            ["approvals.id"],
            name=op.f("fk_agent_runs_pending_approval_id_approvals"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_agent_runs")),
        sa.UniqueConstraint("graph_thread_id", name=op.f("uq_agent_runs_graph_thread_id")),
    )
    op.create_index(
        "ix_agent_runs_status_started",
        "agent_runs",
        ["status", "started_at"],
        unique=False,
    )
    op.create_index(
        "ix_agent_runs_conversation",
        "agent_runs",
        ["conversation_id", "started_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_agent_runs_conversation", table_name="agent_runs")
    op.drop_index("ix_agent_runs_status_started", table_name="agent_runs")
    op.drop_table("agent_runs")
