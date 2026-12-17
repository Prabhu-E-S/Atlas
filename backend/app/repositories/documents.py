"""Parameterized SQLAlchemy repository for documents, versions, chunks, and vectors."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from app.database.models.documents import (
    ChunkEmbedding,
    Document,
    DocumentChunk,
    DocumentVersion,
)
from app.database.models.knowledge import Project


class DocumentRepository:
    """Encapsulates ORM queries for document ingestion, indexing, and retrieval filtering."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def get_project_name(self, project_id: UUID | None) -> str | None:
        if project_id is None:
            return None
        stmt = select(Project.name).where(Project.id == project_id)
        return self._session.scalar(stmt)

    def create_document(
        self,
        *,
        title: str,
        original_filename: str,
        file_extension: str,
        mime_type: str,
        project_id: UUID | None = None,
        source_record_id: UUID | None = None,
    ) -> Document:
        now = datetime.now(UTC)
        doc = Document(
            title=title,
            original_filename=original_filename,
            file_extension=file_extension,
            mime_type=mime_type,
            project_id=project_id,
            source_record_id=source_record_id,
            status="active",
            created_at=now,
            updated_at=now,
        )
        self._session.add(doc)
        self._session.flush()
        return doc

    def get_document(self, document_id: UUID) -> Document | None:
        return self._session.get(Document, document_id)

    def count_active_documents(self) -> int:
        stmt = select(func.count(Document.id)).where(Document.status == "active")
        return int(self._session.scalar(stmt) or 0)

    def list_documents(
        self,
        *,
        project_id: UUID | None = None,
        limit: int = 30,
        offset: int = 0,
    ) -> tuple[list[Document], int]:
        filters = [Document.status == "active"]
        if project_id is not None:
            filters.append(Document.project_id == project_id)

        total_stmt = select(func.count(Document.id)).where(*filters)
        total = int(self._session.scalar(total_stmt) or 0)

        stmt = (
            select(Document)
            .where(*filters)
            .order_by(Document.updated_at.desc(), Document.id.desc())
            .limit(limit)
            .offset(offset)
        )
        return list(self._session.scalars(stmt).all()), total

    def get_current_version(self, document_id: UUID) -> DocumentVersion | None:
        stmt = (
            select(DocumentVersion)
            .where(
                DocumentVersion.document_id == document_id,
                DocumentVersion.is_current.is_(True),
            )
            .order_by(DocumentVersion.version_number.desc())
            .limit(1)
        )
        return self._session.scalar(stmt)

    def list_versions(self, document_id: UUID) -> list[DocumentVersion]:
        stmt = (
            select(DocumentVersion)
            .where(DocumentVersion.document_id == document_id)
            .order_by(DocumentVersion.version_number.desc())
        )
        return list(self._session.scalars(stmt).all())

    def mark_previous_versions_stale(self, document_id: UUID) -> None:
        """Mark prior versions non-current and mark all existing chunks stale."""
        self._session.execute(
            update(DocumentVersion)
            .where(
                DocumentVersion.document_id == document_id,
                DocumentVersion.is_current.is_(True),
            )
            .values(is_current=False)
        )
        self._session.execute(
            update(DocumentChunk)
            .where(
                DocumentChunk.document_id == document_id,
                DocumentChunk.is_stale.is_(False),
            )
            .values(is_stale=True)
        )
        self._session.flush()

    def create_version(
        self,
        *,
        document_id: UUID,
        version_number: int,
        storage_path: str,
        origin_path: str | None,
        content_hash: str,
        file_size_bytes: int,
        extraction_status: str,
        embedding_status: str,
        page_count: int | None,
        parse_error: str | None = None,
        source_metadata: dict[str, Any] | None = None,
    ) -> DocumentVersion:
        now = datetime.now(UTC)
        version = DocumentVersion(
            document_id=document_id,
            version_number=version_number,
            storage_path=storage_path,
            origin_path=origin_path,
            content_hash=content_hash,
            file_size_bytes=file_size_bytes,
            extraction_status=extraction_status,
            parse_error=parse_error,
            embedding_status=embedding_status,
            page_count=page_count,
            is_current=True,
            imported_at=now,
            source_metadata=source_metadata,
        )
        self._session.add(version)
        self._session.flush()
        return version

    def add_chunks(
        self,
        *,
        document_id: UUID,
        version_id: UUID,
        chunk_specs: list[dict[str, Any]],
    ) -> list[DocumentChunk]:
        now = datetime.now(UTC)
        rows: list[DocumentChunk] = []
        for spec in chunk_specs:
            chunk = DocumentChunk(
                document_id=document_id,
                document_version_id=version_id,
                chunk_index=int(spec["chunk_index"]),
                content=str(spec["content"]),
                char_start=int(spec["char_start"]),
                char_end=int(spec["char_end"]),
                page_number=spec.get("page_number"),
                heading=spec.get("heading"),
                paragraph_index=spec.get("paragraph_index"),
                source_location=str(spec["source_location"]),
                is_stale=False,
                created_at=now,
            )
            self._session.add(chunk)
            rows.append(chunk)
        self._session.flush()
        return rows

    def list_chunks_for_version(
        self,
        *,
        version_id: UUID,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[DocumentChunk], int]:
        total_stmt = select(func.count(DocumentChunk.id)).where(
            DocumentChunk.document_version_id == version_id
        )
        total = int(self._session.scalar(total_stmt) or 0)

        stmt = (
            select(DocumentChunk)
            .where(DocumentChunk.document_version_id == version_id)
            .order_by(DocumentChunk.chunk_index.asc())
            .limit(limit)
            .offset(offset)
        )
        return list(self._session.scalars(stmt).all()), total

    def get_all_chunks_for_version(self, version_id: UUID) -> list[DocumentChunk]:
        stmt = (
            select(DocumentChunk)
            .where(
                DocumentChunk.document_version_id == version_id,
                DocumentChunk.is_stale.is_(False),
            )
            .order_by(DocumentChunk.chunk_index.asc())
        )
        return list(self._session.scalars(stmt).all())

    def replace_version_embeddings(
        self,
        *,
        chunks: list[DocumentChunk],
        vectors: list[list[float]],
        embedding_model: str,
        vector_backend: str,
    ) -> None:
        if not chunks:
            return
        chunk_ids = [c.id for c in chunks]
        self._session.execute(
            delete(ChunkEmbedding).where(ChunkEmbedding.chunk_id.in_(chunk_ids))
        )
        now = datetime.now(UTC)
        for chunk, vec in zip(chunks, vectors, strict=True):
            emb = ChunkEmbedding(
                chunk_id=chunk.id,
                embedding_model=embedding_model,
                embedding_dimension=len(vec),
                vector_backend=vector_backend,
                embedding_vector=vec,
                created_at=now,
            )
            self._session.add(emb)
        self._session.flush()

    def get_chunk_embedding_map(
        self, chunk_ids: list[UUID]
    ) -> dict[UUID, ChunkEmbedding]:
        if not chunk_ids:
            return {}
        stmt = select(ChunkEmbedding).where(ChunkEmbedding.chunk_id.in_(chunk_ids))
        rows = self._session.scalars(stmt).all()
        return {row.chunk_id: row for row in rows}

    def get_version_embedding_summary(
        self, version_id: UUID
    ) -> tuple[int, str | None, int | None, str | None]:
        count_stmt = select(func.count(DocumentChunk.id)).where(
            DocumentChunk.document_version_id == version_id
        )
        chunk_count = int(self._session.scalar(count_stmt) or 0)

        emb_stmt = (
            select(
                ChunkEmbedding.embedding_model,
                ChunkEmbedding.embedding_dimension,
                ChunkEmbedding.vector_backend,
            )
            .join(DocumentChunk, ChunkEmbedding.chunk_id == DocumentChunk.id)
            .where(DocumentChunk.document_version_id == version_id)
            .limit(1)
        )
        row = self._session.execute(emb_stmt).first()
        if row is None:
            return chunk_count, None, None, None
        return chunk_count, str(row[0]), int(row[1]), str(row[2])

    def list_searchable_candidates(
        self,
        *,
        project_id: UUID | None = None,
        document_ids: list[UUID] | None = None,
        file_extensions: list[str] | None = None,
        max_candidates: int = 1000,
    ) -> list[tuple[DocumentChunk, Document, ChunkEmbedding | None]]:
        """Return pre-filtered active, non-stale chunks with document and optional vector."""
        filters = [
            Document.status == "active",
            DocumentVersion.is_current.is_(True),
            DocumentChunk.is_stale.is_(False),
        ]
        if project_id is not None:
            filters.append(Document.project_id == project_id)
        if document_ids:
            filters.append(Document.id.in_(document_ids))
        if file_extensions:
            filters.append(Document.file_extension.in_(file_extensions))

        stmt = (
            select(DocumentChunk, Document, ChunkEmbedding)
            .join(
                DocumentVersion,
                DocumentChunk.document_version_id == DocumentVersion.id,
            )
            .join(Document, DocumentChunk.document_id == Document.id)
            .outerjoin(
                ChunkEmbedding,
                ChunkEmbedding.chunk_id == DocumentChunk.id,
            )
            .where(*filters)
            .order_by(Document.updated_at.desc(), DocumentChunk.chunk_index.asc())
            .limit(max_candidates)
        )
        rows = self._session.execute(stmt).all()
        return [(row[0], row[1], row[2]) for row in rows]

    def delete_document(self, document_id: UUID) -> tuple[bool, list[str], UUID | None]:
        """Delete a document (cascading versions/chunks/embeddings); return file paths."""
        doc = self.get_document(document_id)
        if doc is None:
            return False, [], None
        storage_paths = [v.storage_path for v in doc.versions]
        source_id = doc.source_record_id
        self._session.delete(doc)
        self._session.flush()
        return True, storage_paths, source_id
