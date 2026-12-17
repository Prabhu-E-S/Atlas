"""Format parser registry for local documents."""

from __future__ import annotations

from collections.abc import Callable

from fastapi import status

from app.core.errors import AtlasAPIError
from app.documents.parsers.base import ParsedDocument, ParsedSegment, validate_document_input
from app.documents.parsers.docx_parser import parse_docx_bytes
from app.documents.parsers.pdf_parser import parse_pdf_bytes
from app.documents.parsers.text_parser import parse_text_bytes

ParserFunc = Callable[[bytes], ParsedDocument]

_PARSERS: dict[str, ParserFunc] = {
    ".pdf": parse_pdf_bytes,
    ".docx": parse_docx_bytes,
    ".md": lambda raw: parse_text_bytes(raw, is_markdown=True),
    ".markdown": lambda raw: parse_text_bytes(raw, is_markdown=True),
    ".txt": lambda raw: parse_text_bytes(raw, is_markdown=False),
}


def parse_document_bytes(extension: str, raw_bytes: bytes) -> ParsedDocument:
    """Dispatch extraction safely for a validated document extension."""
    parser = _PARSERS.get(extension.lower())
    if parser is None:
        raise AtlasAPIError(
            code="unsupported_file_type",
            message=f"No parser registered for extension '{extension}'.",
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
        )
    return parser(raw_bytes)


__all__ = [
    "ParsedDocument",
    "ParsedSegment",
    "parse_document_bytes",
    "validate_document_input",
]
