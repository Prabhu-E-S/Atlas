"""Safe Markdown and plain text extraction adapters."""

from __future__ import annotations

import re

from fastapi import status

from app.core.errors import AtlasAPIError
from app.documents.parsers.base import ParsedDocument, ParsedSegment

_HEADING_RE = re.compile(r"^\s{0,3}(#{1,6})\s+(.+?)\s*#*\s*$")


def parse_text_bytes(raw_bytes: bytes, *, is_markdown: bool) -> ParsedDocument:
    """Decode UTF-8 text/Markdown bytes into heading- and paragraph-indexed segments."""
    try:
        decoded = raw_bytes.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise AtlasAPIError(
            code="document_parse_failed",
            message="Text or Markdown file must be valid UTF-8 encoded text.",
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        ) from exc

    segments: list[ParsedSegment] = []
    current_heading: str | None = None
    para_lines: list[str] = []
    para_idx = 0

    def _flush_paragraph() -> None:
        nonlocal para_idx
        if not para_lines:
            return
        joined = "\n".join(para_lines).strip()
        para_lines.clear()
        if not joined:
            return
        para_idx += 1
        segments.append(
            ParsedSegment(
                text=joined,
                heading=current_heading,
                paragraph_index=para_idx,
            )
        )

    for line in decoded.splitlines():
        if is_markdown:
            match = _HEADING_RE.match(line)
            if match:
                _flush_paragraph()
                current_heading = match.group(2).strip()[:280]
                continue
        if not line.strip():
            _flush_paragraph()
            continue
        para_lines.append(line.rstrip())

    _flush_paragraph()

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
            message="No readable text was found in this document.",
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        )

    return ParsedDocument(
        segments=segments,
        page_count=None,
        extractor="markdown" if is_markdown else "plain_text",
    )
