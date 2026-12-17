"""Safe DOCX extraction adapter using python-docx."""

from __future__ import annotations

import io

from docx import Document as DocxDocument
from fastapi import status

from app.core.errors import AtlasAPIError
from app.documents.parsers.base import ParsedDocument, ParsedSegment


def parse_docx_bytes(raw_bytes: bytes) -> ParsedDocument:
    """Extract heading and paragraph segments from a DOCX buffer safely."""
    try:
        doc = DocxDocument(io.BytesIO(raw_bytes))
    except Exception as exc:
        raise AtlasAPIError(
            code="document_parse_failed",
            message=f"Unable to parse DOCX file: {exc}",
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        ) from exc

    segments: list[ParsedSegment] = []
    current_heading: str | None = None
    para_idx = 0

    for para in doc.paragraphs:
        text = " ".join(para.text.split())
        if not text:
            continue
        style_name = str(para.style.name if para.style and para.style.name else "")
        if style_name.startswith(("Heading", "Title")):
            current_heading = text[:280]
            continue
        para_idx += 1
        segments.append(
            ParsedSegment(
                text=text,
                heading=current_heading,
                paragraph_index=para_idx,
            )
        )

    for table in doc.tables:
        for row in table.rows:
            cells = [" ".join(cell.text.split()) for cell in row.cells]
            row_text = " | ".join(c for c in cells if c)
            if row_text:
                para_idx += 1
                segments.append(
                    ParsedSegment(
                        text=row_text,
                        heading=current_heading,
                        paragraph_index=para_idx,
                    )
                )

    if not segments and current_heading:
        segments.append(
            ParsedSegment(
                text=current_heading,
                heading=current_heading,
                paragraph_index=1,
            )
        )

    if not segments:
        raise AtlasAPIError(
            code="empty_extracted_text",
            message="No readable text was found in this DOCX file.",
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        )

    return ParsedDocument(segments=segments, page_count=None, extractor="python-docx")
