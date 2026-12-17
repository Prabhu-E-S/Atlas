"""Create structured knowledge and evidence tables.

Revision ID: 0002_knowledge_evidence
Revises: 0001_conversations
Create Date: 2026-12-17
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0002_knowledge_evidence"
down_revision: str | Sequence[str] | None = "0001_conversations"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "source_records",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("source_type", sa.String(length=64), nullable=False),
        sa.Column("external_id", sa.String(length=255), nullable=False),
        sa.Column("uri", sa.String(length=1024), nullable=True),
        sa.Column("title", sa.String(length=300), nullable=True),
        sa.Column("content_hash", sa.String(length=128), nullable=True),
        sa.Column("observed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("source_updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("freshness_status", sa.String(length=32), nullable=False),
        sa.Column("metadata", sa.JSON(), nullable=True),
        sa.CheckConstraint(
            "freshness_status IN ('current', 'stale', 'unavailable')",
            name=op.f("ck_source_records_freshness_valid"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_source_records")),
        sa.UniqueConstraint(
            "source_type",
            "external_id",
            name=op.f("uq_source_records_source_type"),
        ),
    )
    op.create_index(
        "ix_source_records_type_observed",
        "source_records",
        ["source_type", "observed_at"],
        unique=False,
    )
    op.create_index(
        "ix_source_records_source_updated",
        "source_records",
        ["source_updated_at"],
        unique=False,
    )

    op.create_table(
        "projects",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("start_date", sa.Date(), nullable=True),
        sa.Column("target_date", sa.Date(), nullable=True),
        sa.Column("review_status", sa.String(length=32), nullable=False),
        sa.Column("conflict_note", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "status IN ('active', 'paused', 'completed', 'archived')",
            name=op.f("ck_projects_status_valid"),
        ),
        sa.CheckConstraint(
            "review_status IN ('clear', 'conflicting', 'needs_review')",
            name=op.f("ck_projects_review_status_valid"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_projects")),
    )
    op.create_index(
        "ix_projects_status_target",
        "projects",
        ["status", "target_date"],
        unique=False,
    )

    op.create_table(
        "people",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("display_name", sa.String(length=200), nullable=False),
        sa.Column("email_hash_or_local_ref", sa.String(length=255), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_people")),
        sa.UniqueConstraint(
            "email_hash_or_local_ref",
            name=op.f("uq_people_email_hash_or_local_ref"),
        ),
    )

    op.create_table(
        "tasks",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("title", sa.String(length=300), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("priority", sa.String(length=32), nullable=False),
        sa.Column("due_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("project_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("source_record_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("review_status", sa.String(length=32), nullable=False),
        sa.Column("conflict_note", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "status IN ('todo', 'in_progress', 'blocked', 'done', 'cancelled')",
            name=op.f("ck_tasks_status_valid"),
        ),
        sa.CheckConstraint(
            "priority IN ('low', 'medium', 'high', 'urgent')",
            name=op.f("ck_tasks_priority_valid"),
        ),
        sa.CheckConstraint(
            "review_status IN ('clear', 'conflicting', 'needs_review')",
            name=op.f("ck_tasks_review_status_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["projects.id"],
            name=op.f("fk_tasks_project_id_projects"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["source_record_id"],
            ["source_records.id"],
            name=op.f("fk_tasks_source_record_id_source_records"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_tasks")),
    )
    op.create_index("ix_tasks_status_due", "tasks", ["status", "due_at"], unique=False)
    op.create_index("ix_tasks_project_status", "tasks", ["project_id", "status"], unique=False)
    op.create_index("ix_tasks_source_record", "tasks", ["source_record_id"], unique=False)

    op.create_table(
        "decisions",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("title", sa.String(length=300), nullable=False),
        sa.Column("decision_text", sa.Text(), nullable=False),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("project_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("superseded_by_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("conflict_note", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "status IN ('active', 'superseded', 'conflicting', 'needs_review')",
            name=op.f("ck_decisions_status_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["projects.id"],
            name=op.f("fk_decisions_project_id_projects"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["superseded_by_id"],
            ["decisions.id"],
            name=op.f("fk_decisions_superseded_by_id_decisions"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_decisions")),
    )
    op.create_index(
        "ix_decisions_project_status",
        "decisions",
        ["project_id", "status", "decided_at"],
        unique=False,
    )

    op.create_table(
        "calendar_events",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("external_id", sa.String(length=255), nullable=True),
        sa.Column("title", sa.String(length=300), nullable=False),
        sa.Column("start_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("end_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("all_day", sa.Boolean(), nullable=False),
        sa.Column("timezone_name", sa.String(length=64), nullable=False),
        sa.Column("project_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("source_record_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["projects.id"],
            name=op.f("fk_calendar_events_project_id_projects"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["source_record_id"],
            ["source_records.id"],
            name=op.f("fk_calendar_events_source_record_id_source_records"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_calendar_events")),
        sa.UniqueConstraint("external_id", name=op.f("uq_calendar_events_external_id")),
    )
    op.create_index(
        "ix_calendar_events_window",
        "calendar_events",
        ["start_at", "end_at"],
        unique=False,
    )
    op.create_index(
        "ix_calendar_events_project",
        "calendar_events",
        ["project_id"],
        unique=False,
    )

    op.create_table(
        "relationships",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("subject_type", sa.String(length=64), nullable=False),
        sa.Column("subject_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("predicate", sa.String(length=64), nullable=False),
        sa.Column("object_type", sa.String(length=64), nullable=False),
        sa.Column("object_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("confidence", sa.Float(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "predicate IN ('belongs_to_project', 'blocks', 'depends_on', "
            "'mentions_person', 'supports_decision', 'linked_to_event')",
            name=op.f("ck_relationships_predicate_valid"),
        ),
        sa.CheckConstraint(
            "subject_type IN ('project', 'person', 'task', 'decision', "
            "'calendar_event', 'source_record')",
            name=op.f("ck_relationships_subject_type_valid"),
        ),
        sa.CheckConstraint(
            "object_type IN ('project', 'person', 'task', 'decision', "
            "'calendar_event', 'source_record')",
            name=op.f("ck_relationships_object_type_valid"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_relationships")),
        sa.UniqueConstraint(
            "subject_type",
            "subject_id",
            "predicate",
            "object_type",
            "object_id",
            name=op.f("uq_relationships_subject_type"),
        ),
    )
    op.create_index(
        "ix_relationships_subject",
        "relationships",
        ["subject_type", "subject_id"],
        unique=False,
    )
    op.create_index(
        "ix_relationships_object",
        "relationships",
        ["object_type", "object_id"],
        unique=False,
    )

    op.create_table(
        "evidence_links",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("record_type", sa.String(length=64), nullable=False),
        sa.Column("record_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("source_record_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("excerpt_ref", sa.Text(), nullable=True),
        sa.Column("extraction_method", sa.String(length=64), nullable=False),
        sa.Column("confidence", sa.Float(), nullable=True),
        sa.Column("is_derived", sa.Boolean(), nullable=False),
        sa.Column("conflict_flag", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "record_type IN ('project', 'person', 'task', 'decision', 'calendar_event', 'claim')",
            name=op.f("ck_evidence_links_record_type_valid"),
        ),
        sa.CheckConstraint(
            "extraction_method IN ('manual', 'provider_sync', 'rule_extracted', 'model_derived')",
            name=op.f("ck_evidence_links_extraction_method_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["source_record_id"],
            ["source_records.id"],
            name=op.f("fk_evidence_links_source_record_id_source_records"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_evidence_links")),
    )
    op.create_index(
        "ix_evidence_links_record",
        "evidence_links",
        ["record_type", "record_id"],
        unique=False,
    )
    op.create_index(
        "ix_evidence_links_source",
        "evidence_links",
        ["source_record_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_evidence_links_source", table_name="evidence_links")
    op.drop_index("ix_evidence_links_record", table_name="evidence_links")
    op.drop_table("evidence_links")

    op.drop_index("ix_relationships_object", table_name="relationships")
    op.drop_index("ix_relationships_subject", table_name="relationships")
    op.drop_table("relationships")

    op.drop_index("ix_calendar_events_project", table_name="calendar_events")
    op.drop_index("ix_calendar_events_window", table_name="calendar_events")
    op.drop_table("calendar_events")

    op.drop_index("ix_decisions_project_status", table_name="decisions")
    op.drop_table("decisions")

    op.drop_index("ix_tasks_source_record", table_name="tasks")
    op.drop_index("ix_tasks_project_status", table_name="tasks")
    op.drop_index("ix_tasks_status_due", table_name="tasks")
    op.drop_table("tasks")

    op.drop_table("people")

    op.drop_index("ix_projects_status_target", table_name="projects")
    op.drop_table("projects")

    op.drop_index("ix_source_records_source_updated", table_name="source_records")
    op.drop_index("ix_source_records_type_observed", table_name="source_records")
    op.drop_table("source_records")
