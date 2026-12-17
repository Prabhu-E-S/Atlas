"""Add Phase 10 integration connection, GitHub repository, sync run, and object map tables.

Revision ID: 0007_github_integration
Revises: 0006_specialized_agents
Create Date: 2026-12-18
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0007_github_integration"
down_revision: str | Sequence[str] | None = "0006_specialized_agents"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "integration_connections",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("provider", sa.String(length=32), nullable=False),
        sa.Column("account_label", sa.String(length=200), nullable=True),
        sa.Column("auth_mode", sa.String(length=48), nullable=False),
        sa.Column("credential_ref", sa.String(length=255), nullable=True),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("selected_scopes_json", sa.JSON(), nullable=True),
        sa.Column("metadata_json", sa.JSON(), nullable=True),
        sa.Column("last_validated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_synced_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "status IN ('connected', 'disconnected', 'error', 'stale')",
            name=op.f("ck_integration_connections_status_valid"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_integration_connections")),
        sa.UniqueConstraint("provider", name=op.f("uq_integration_connections_provider")),
    )

    op.create_table(
        "github_repositories",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("connection_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("full_name", sa.String(length=255), nullable=False),
        sa.Column("repo_external_id", sa.String(length=128), nullable=False),
        sa.Column("html_url", sa.String(length=1024), nullable=False),
        sa.Column("default_branch", sa.String(length=128), nullable=True),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("is_private", sa.Boolean(), nullable=False),
        sa.Column("is_selected", sa.Boolean(), nullable=False),
        sa.Column("linked_project_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("sync_cursor_updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_synced_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_sync_status", sa.String(length=32), nullable=False),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("open_issues_count", sa.Integer(), nullable=False),
        sa.Column("open_prs_count", sa.Integer(), nullable=False),
        sa.Column("recent_commits_count", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "last_sync_status IN ('idle', 'ok', 'stale', 'error')",
            name=op.f("ck_github_repositories_sync_status_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["connection_id"],
            ["integration_connections.id"],
            name=op.f("fk_github_repositories_connection_id_integration_connections"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["linked_project_id"],
            ["projects.id"],
            name=op.f("fk_github_repositories_linked_project_id_projects"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_github_repositories")),
        sa.UniqueConstraint(
            "connection_id",
            "full_name",
            name=op.f("uq_github_repositories_conn_repo_unique"),
        ),
    )
    op.create_index(
        "ix_github_repos_selected_project",
        "github_repositories",
        ["is_selected", "linked_project_id"],
        unique=False,
    )

    op.create_table(
        "integration_sync_runs",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("connection_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("provider", sa.String(length=32), nullable=False),
        sa.Column("repository_full_name", sa.String(length=255), nullable=True),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("sync_mode", sa.String(length=32), nullable=False),
        sa.Column("items_fetched", sa.Integer(), nullable=False),
        sa.Column("items_upserted", sa.Integer(), nullable=False),
        sa.Column("items_skipped", sa.Integer(), nullable=False),
        sa.Column("cursor_before", sa.DateTime(timezone=True), nullable=True),
        sa.Column("cursor_after", sa.DateTime(timezone=True), nullable=True),
        sa.Column("error_code", sa.String(length=64), nullable=True),
        sa.Column("error_detail", sa.Text(), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "status IN ('running', 'completed', 'partial', 'failed', 'rate_limited')",
            name=op.f("ck_integration_sync_runs_status_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["connection_id"],
            ["integration_connections.id"],
            name=op.f("fk_integration_sync_runs_connection_id_integration_connections"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_integration_sync_runs")),
    )
    op.create_index(
        "ix_integration_sync_runs_provider_started",
        "integration_sync_runs",
        ["provider", "started_at"],
        unique=False,
    )

    op.create_table(
        "external_object_map",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("provider", sa.String(length=32), nullable=False),
        sa.Column("object_type", sa.String(length=32), nullable=False),
        sa.Column("external_id", sa.String(length=255), nullable=False),
        sa.Column("repository_full_name", sa.String(length=255), nullable=False),
        sa.Column("html_url", sa.String(length=1024), nullable=True),
        sa.Column("source_record_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("local_project_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("content_hash", sa.String(length=128), nullable=False),
        sa.Column("provider_updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_synced_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["local_project_id"],
            ["projects.id"],
            name=op.f("fk_external_object_map_local_project_id_projects"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["source_record_id"],
            ["source_records.id"],
            name=op.f("fk_external_object_map_source_record_id_source_records"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_external_object_map")),
        sa.UniqueConstraint(
            "provider",
            "object_type",
            "external_id",
            name=op.f("uq_external_object_map_provider_obj_ext"),
        ),
    )
    op.create_index(
        "ix_external_obj_repo_type",
        "external_object_map",
        ["repository_full_name", "object_type"],
        unique=False,
    )
    op.create_index(
        "ix_external_obj_project",
        "external_object_map",
        ["local_project_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_external_obj_project", table_name="external_object_map")
    op.drop_index("ix_external_obj_repo_type", table_name="external_object_map")
    op.drop_table("external_object_map")
    op.drop_index(
        "ix_integration_sync_runs_provider_started",
        table_name="integration_sync_runs",
    )
    op.drop_table("integration_sync_runs")
    op.drop_index("ix_github_repos_selected_project", table_name="github_repositories")
    op.drop_table("github_repositories")
    op.drop_table("integration_connections")
