"""Create local documents, versions, chunks, and embeddings tables.

Revision ID: 0003_documents_rag
Revises: 0002_knowledge_evidence
Create Date: 2026-12-17
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0003_documents_rag"
down_revision: str | Sequence[str] | None = "0002_knowledge_evidence"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "documents",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("title", sa.String(length=300), nullable=False),
        sa.Column("original_filename", sa.String(length=260), nullable=False),
        sa.Column("file_extension", sa.String(length=32), nullable=False),
        sa.Column("mime_type", sa.String(length=128), nullable=False),
        sa.Column("project_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("source_record_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "status IN ('active', 'archived')",
            name=op.f("ck_documents_status_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["projects.id"],
            name=op.f("fk_documents_project_id_projects"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["source_record_id"],
            ["source_records.id"],
            name=op.f("fk_documents_source_record_id_source_records"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_documents")),
    )
    op.create_index(
        "ix_documents_status_updated",
        "documents",
        ["status", "updated_at"],
        unique=False,
    )
    op.create_index(
        "ix_documents_project_status",
        "documents",
        ["project_id", "status"],
        unique=False,
    )

    op.create_table(
        "document_versions",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("document_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("version_number", sa.Integer(), nullable=False),
        sa.Column("storage_path", sa.String(length=1024), nullable=False),
        sa.Column("origin_path", sa.String(length=1024), nullable=True),
        sa.Column("content_hash", sa.String(length=128), nullable=False),
        sa.Column("file_size_bytes", sa.Integer(), nullable=False),
        sa.Column("extraction_status", sa.String(length=32), nullable=False),
        sa.Column("parse_error", sa.Text(), nullable=True),
        sa.Column("embedding_status", sa.String(length=32), nullable=False),
        sa.Column("page_count", sa.Integer(), nullable=True),
        sa.Column("is_current", sa.Boolean(), nullable=False),
        sa.Column("imported_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("source_metadata", sa.JSON(), nullable=True),
        sa.CheckConstraint(
            "extraction_status IN ('pending', 'parsed', 'failed')",
            name=op.f("ck_document_versions_extraction_status_valid"),
        ),
        sa.CheckConstraint(
            "embedding_status IN ('pending', 'indexed', 'partial', 'failed')",
            name=op.f("ck_document_versions_embedding_status_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["document_id"],
            ["documents.id"],
            name=op.f("fk_document_versions_document_id_documents"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_document_versions")),
        sa.UniqueConstraint(
            "document_id",
            "version_number",
            name=op.f("uq_document_versions_document_id"),
        ),
    )
    op.create_index(
        "ix_document_versions_doc_current",
        "document_versions",
        ["document_id", "is_current"],
        unique=False,
    )
    op.create_index(
        "ix_document_versions_hash",
        "document_versions",
        ["content_hash"],
        unique=False,
    )

    op.create_table(
        "document_chunks",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("document_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("document_version_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("chunk_index", sa.Integer(), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("char_start", sa.Integer(), nullable=False),
        sa.Column("char_end", sa.Integer(), nullable=False),
        sa.Column("page_number", sa.Integer(), nullable=True),
        sa.Column("heading", sa.String(length=300), nullable=True),
        sa.Column("paragraph_index", sa.Integer(), nullable=True),
        sa.Column("source_location", sa.String(length=350), nullable=False),
        sa.Column("is_stale", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["document_id"],
            ["documents.id"],
            name=op.f("fk_document_chunks_document_id_documents"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["document_version_id"],
            ["document_versions.id"],
            name=op.f("fk_document_chunks_document_version_id_document_versions"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_document_chunks")),
        sa.UniqueConstraint(
            "document_version_id",
            "chunk_index",
            name=op.f("uq_document_chunks_document_version_id"),
        ),
    )
    op.create_index(
        "ix_document_chunks_doc_stale",
        "document_chunks",
        ["document_id", "is_stale"],
        unique=False,
    )
    op.create_index(
        "ix_document_chunks_version_idx",
        "document_chunks",
        ["document_version_id", "chunk_index"],
        unique=False,
    )

    op.create_table(
        "chunk_embeddings",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("chunk_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("embedding_model", sa.String(length=128), nullable=False),
        sa.Column("embedding_dimension", sa.Integer(), nullable=False),
        sa.Column("vector_backend", sa.String(length=64), nullable=False),
        sa.Column("embedding_vector", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "vector_backend IN ('local_exact_scan', 'pgvector')",
            name=op.f("ck_chunk_embeddings_vector_backend_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["chunk_id"],
            ["document_chunks.id"],
            name=op.f("fk_chunk_embeddings_chunk_id_document_chunks"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_chunk_embeddings")),
        sa.UniqueConstraint(
            "chunk_id",
            "embedding_model",
            name=op.f("uq_chunk_embeddings_chunk_id"),
        ),
    )
    op.create_index(
        "ix_chunk_embeddings_model_dim",
        "chunk_embeddings",
        ["embedding_model", "embedding_dimension"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_chunk_embeddings_model_dim", table_name="chunk_embeddings")
    op.drop_table("chunk_embeddings")

    op.drop_index("ix_document_chunks_version_idx", table_name="document_chunks")
    op.drop_index("ix_document_chunks_doc_stale", table_name="document_chunks")
    op.drop_table("document_chunks")

    op.drop_index("ix_document_versions_hash", table_name="document_versions")
    op.drop_index("ix_document_versions_doc_current", table_name="document_versions")
    op.drop_table("document_versions")

    op.drop_index("ix_documents_project_status", table_name="documents")
    op.drop_index("ix_documents_status_updated", table_name="documents")
    op.drop_table("documents")
