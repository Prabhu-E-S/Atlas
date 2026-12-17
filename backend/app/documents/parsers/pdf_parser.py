"""Safe PDF extraction adapter using PyMuPDF (fitz)."""

from __future__ import annotations

import fitz  # type: ignore[import-untyped]
from fastapi import status

from app.core.errors import AtlasAPIError
from app.documents.parsers.base import ParsedDocument, ParsedSegment


def parse_pdf_bytes(raw_bytes: bytes) -> ParsedDocument:
    """Extract page-indexed text segments from a PDF buffer without executing content."""
    segments: list[ParsedSegment] = []
    try:
        with fitz.open(stream=raw_bytes, filetype="pdf") as doc:
            if doc.needs_pass:
                raise AtlasAPIError(
                    code="document_parse_failed",
                    message="Password-protected PDFs are not supported without prior decryption.",
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                )
            page_count = len(doc)
            for page_idx in range(page_count):
                page = doc.load_page(page_idx)
                raw_text = str(page.get_text("text") or "").strip()
                if not raw_text:
                    continue
                paragraphs = [p.strip() for p in raw_text.split("\n\n") if p.strip()]
                if not paragraphs:
                    paragraphs = [raw_text]
                for para_idx, para in enumerate(paragraphs, start=1):
                    segments.append(
                        ParsedSegment(
                            text=para,
                            page_number=page_idx + 1,
                            paragraph_index=para_idx,
                        )
                    )
    except AtlasAPIError:
        raise
    except Exception as exc:
        raise AtlasAPIError(
            code="document_parse_failed",
            message=f"Unable to parse PDF content cleanly: {exc}",
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        ) from exc

    if not segments:
        raise AtlasAPIError(
            code="empty_extracted_text",
            message="No extractable text was found in this PDF.",
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        )

    return ParsedDocument(segments=segments, page_count=page_count, extractor="pymupdf")
