"""Base types and strict file validation for local document ingestion."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from fastapi import status

from app.core.errors import AtlasAPIError

SUPPORTED_MIME_BY_EXTENSION: dict[str, str] = {
    ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".md": "text/markdown",
    ".markdown": "text/markdown",
    ".txt": "text/plain",
}


@dataclass(slots=True)
class ParsedSegment:
    """Extracted text segment retaining original document structural coordinates."""

    text: str
    page_number: int | None = None
    heading: str | None = None
    paragraph_index: int | None = None


@dataclass(slots=True)
class ParsedDocument:
    """Structured extraction output returned by all format adapters."""

    segments: list[ParsedSegment]
    page_count: int | None
    extractor: str


def sanitize_filename(raw_name: str) -> str:
    """Strip directory traversal components and normalize a safe filename."""
    basename = Path(raw_name.replace("\\", "/")).name.strip()
    cleaned = "".join(ch if ch.isalnum() or ch in "._- " else "_" for ch in basename).strip()
    return cleaned or "document.txt"


def validate_document_input(
    *,
    filename: str,
    raw_bytes: bytes,
    max_bytes: int,
) -> tuple[str, str, str]:
    """Validate file extension, size bounds, and magic header safety.

    Returns `(safe_filename, normalized_extension, canonical_mime_type)`.
    """
    safe_name = sanitize_filename(filename)
    ext = Path(safe_name).suffix.lower()
    if ext not in SUPPORTED_MIME_BY_EXTENSION:
        raise AtlasAPIError(
            code="unsupported_file_type",
            message=(
                f"Unsupported file extension '{ext or '(none)'}'. "
                "Supported formats: PDF, DOCX, Markdown (.md), and TXT."
            ),
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
        )

    size = len(raw_bytes)
    if size == 0:
        raise AtlasAPIError(
            code="empty_file",
            message="Uploaded document is empty (0 bytes).",
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        )
    if size > max_bytes:
        raise AtlasAPIError(
            code="file_too_large",
            message=(
                f"Document size ({size} bytes) exceeds maximum limit of "
                f"{max_bytes} bytes."
            ),
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
        )

    if ext == ".pdf" and not raw_bytes.lstrip().startswith(b"%PDF-"):
        raise AtlasAPIError(
            code="invalid_file_content",
            message="File claims .pdf extension but lacks a valid %PDF header.",
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        )
    if ext == ".docx" and not raw_bytes.startswith(b"PK"):
        raise AtlasAPIError(
            code="invalid_file_content",
            message="File claims .docx extension but is not a valid DOCX archive.",
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        )
    if ext in {".md", ".markdown", ".txt"} and b"\x00" in raw_bytes[:4096]:
        raise AtlasAPIError(
            code="invalid_file_content",
            message="Binary NUL bytes detected inside a text or Markdown file.",
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        )

    return safe_name, ext, SUPPORTED_MIME_BY_EXTENSION[ext]
