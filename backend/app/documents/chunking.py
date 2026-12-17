"""Deterministic document chunking preserving page, heading, and paragraph coordinates."""

from __future__ import annotations

from dataclasses import dataclass

from app.documents.parsers.base import ParsedDocument, ParsedSegment


@dataclass(slots=True)
class TextChunk:
    """Chunk produced for indexing with exact source location metadata."""

    chunk_index: int
    content: str
    char_start: int
    char_end: int
    page_number: int | None
    heading: str | None
    paragraph_index: int | None
    source_location: str


def format_source_location(
    *,
    page_number: int | None = None,
    heading: str | None = None,
    paragraph_index: int | None = None,
    chunk_index: int = 0,
) -> str:
    """Format a readable location label for citations and previews."""
    parts: list[str] = []
    if page_number is not None:
        parts.append(f"Page {page_number}")
    if heading:
        parts.append(f"Section: {heading}")
    if paragraph_index is not None:
        parts.append(f"Para {paragraph_index}")
    if not parts:
        parts.append(f"Chunk {chunk_index + 1}")
    return " • ".join(parts)


def _split_long_text(text: str, *, max_chars: int, overlap_chars: int) -> list[str]:
    cleaned = text.strip()
    if len(cleaned) <= max_chars:
        return [cleaned] if cleaned else []

    slices: list[str] = []
    step_floor = max(1, max_chars - max(0, min(overlap_chars, max_chars // 2)))
    start = 0
    total = len(cleaned)

    while start < total:
        end = min(total, start + max_chars)
        if end < total:
            # Prefer breaking near sentence end or whitespace rather than mid-word.
            window = cleaned[start:end]
            split_at = max(window.rfind(". "), window.rfind("\n"), window.rfind(" "))
            if split_at >= int(max_chars * 0.45):
                end = start + split_at + 1
        piece = cleaned[start:end].strip()
        if piece:
            slices.append(piece)
        if end >= total:
            break
        next_start = max(start + 1, end - overlap_chars)
        start = max(next_start, start + step_floor) if next_start <= start else next_start

    return slices


def chunk_parsed_document(
    parsed: ParsedDocument,
    *,
    max_chars: int = 900,
    overlap_chars: int = 120,
) -> list[TextChunk]:
    """Convert parsed segments into ordered chunks retaining source-location metadata."""
    chunks: list[TextChunk] = []
    buffer_texts: list[str] = []
    buffer_meta: ParsedSegment | None = None
    running_offset = 0

    def _emit_buffer() -> None:
        nonlocal running_offset
        if not buffer_texts or buffer_meta is None:
            return
        combined = "\n\n".join(buffer_texts).strip()
        buffer_texts.clear()
        meta = buffer_meta
        if not combined:
            return

        for piece in _split_long_text(combined, max_chars=max_chars, overlap_chars=overlap_chars):
            idx = len(chunks)
            start_pos = running_offset
            end_pos = start_pos + len(piece)
            running_offset = end_pos + 1
            chunks.append(
                TextChunk(
                    chunk_index=idx,
                    content=piece,
                    char_start=start_pos,
                    char_end=end_pos,
                    page_number=meta.page_number,
                    heading=meta.heading,
                    paragraph_index=meta.paragraph_index,
                    source_location=format_source_location(
                        page_number=meta.page_number,
                        heading=meta.heading,
                        paragraph_index=meta.paragraph_index,
                        chunk_index=idx,
                    ),
                )
            )

    for seg in parsed.segments:
        text = seg.text.strip()
        if not text:
            continue

        if buffer_meta is None:
            buffer_meta = seg
            buffer_texts.append(text)
            continue

        same_scope = (
            seg.page_number == buffer_meta.page_number
            and seg.heading == buffer_meta.heading
        )
        projected_len = sum(len(t) for t in buffer_texts) + 2 + len(text)
        if same_scope and projected_len <= max_chars:
            buffer_texts.append(text)
        else:
            _emit_buffer()
            buffer_meta = seg
            buffer_texts.append(text)

    _emit_buffer()
    return chunks
