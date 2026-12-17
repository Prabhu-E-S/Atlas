"""Add specialized agent supervisor columns to agent_runs.

Revision ID: 0006_specialized_agents
Revises: 0005_langgraph_workflows
Create Date: 2026-12-17
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0006_specialized_agents"
down_revision: str | Sequence[str] | None = "0005_langgraph_workflows"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("agent_runs", sa.Column("delegated_agents", sa.JSON(), nullable=True))
    op.add_column("agent_runs", sa.Column("agent_outputs", sa.JSON(), nullable=True))
    op.add_column("agent_runs", sa.Column("disagreements", sa.JSON(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("agent_runs") as batch_op:
        batch_op.drop_column("disagreements")
        batch_op.drop_column("agent_outputs")
        batch_op.drop_column("delegated_agents")
