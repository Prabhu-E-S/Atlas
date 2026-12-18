"""Normalizers converting Gmail API v1 payloads into ATLAS SourceRecord metadata."""

from __future__ import annotations

import base64
import hashlib
import html
import json
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import Any

_HTML_TAG_RE = re.compile(r"<[^>]+>")
_WHITESPACE_RE = re.compile(r"\s+")
_MAX_EXCERPT_CHARS = 1200

EXCLUDED_GMAIL_LABELS = frozenset(
    {
        "CATEGORY_PROMOTIONS",
        "CATEGORY_UPDATES",
        "CATEGORY_SOCIAL",
        "CATEGORY_FORUMS",
        "TRASH",
        "SPAM",
        "DRAFT",
    }
)


def is_primary_inbox_labels(labels: list[str] | set[str] | tuple[str, ...]) -> bool:
    """Return True only for active INBOX mail outside Promotions/Updates/Social/Forums/Trash."""
    upper = {str(lbl).strip().upper() for lbl in labels if str(lbl).strip()}
    if "INBOX" not in upper:
        return False
    return not any(lbl in EXCLUDED_GMAIL_LABELS for lbl in upper)


@dataclass(frozen=True, slots=True)
class NormalizedGmailMessage:
    """Canonical ATLAS representation of a synced read-only Gmail message."""

    external_id: str
    thread_id: str | None
    subject: str
    sender: str
    recipients: list[str]
    received_at: datetime | None
    snippet: str
    body_excerpt: str
    labels: list[str]
    has_attachments: bool
    is_unread: bool
    html_url: str
    content_hash: str
    history_id: str | None

    def to_metadata(self) -> dict[str, Any]:
        """Return safe SourceRecord metadata dictionary tagged as untrusted external content."""
        return {
            "provider": "gmail",
            "external_id": self.external_id,
            "thread_id": self.thread_id,
            "subject": self.subject,
            "sender": self.sender,
            "recipients": self.recipients,
            "received_at": self.received_at.isoformat() if self.received_at else None,
            "snippet": self.snippet,
            "body_excerpt": self.body_excerpt,
            "labels": self.labels,
            "has_attachments": self.has_attachments,
            "is_unread": self.is_unread,
            "html_url": self.html_url,
            "history_id": self.history_id,
            "untrusted_origin": True,
        }


def _decode_base64url(data: str | None) -> str:
    if not data:
        return ""
    padded = data + "=" * (-len(data) % 4)
    try:
        raw = base64.urlsafe_b64decode(padded.encode("ascii"))
        return raw.decode("utf-8", errors="replace")
    except Exception:
        return ""


def _strip_html(text: str) -> str:
    without_tags = _HTML_TAG_RE.sub(" ", text)
    return html.unescape(without_tags)


def _collapse_excerpt(text: str, limit: int = _MAX_EXCERPT_CHARS) -> str:
    cleaned = _WHITESPACE_RE.sub(" ", text).strip()
    if len(cleaned) <= limit:
        return cleaned
    return cleaned[: limit - 3].rstrip() + "..."


def _extract_body_and_attachments(payload: dict[str, Any] | None) -> tuple[str, bool]:
    plain_chunks: list[str] = []
    html_chunks: list[str] = []
    has_attachments = False

    def walk(part: dict[str, Any]) -> None:
        nonlocal has_attachments
        filename = str(part.get("filename") or "").strip()
        body = part.get("body") if isinstance(part.get("body"), dict) else {}
        if filename or body.get("attachmentId"):
            has_attachments = True

        mime = str(part.get("mimeType") or "").lower()
        data = body.get("data")
        if isinstance(data, str) and data and mime in {"text/plain", "text/html", ""}:
            decoded = _decode_base64url(data)
            if mime == "text/html":
                html_chunks.append(_strip_html(decoded))
            elif mime == "text/plain" or not mime.startswith("multipart/"):
                plain_chunks.append(decoded)

        subparts = part.get("parts")
        if isinstance(subparts, list):
            for child in subparts:
                if isinstance(child, dict):
                    walk(child)

    if isinstance(payload, dict):
        walk(payload)

    combined = "\n".join(plain_chunks).strip() or "\n".join(html_chunks).strip()
    return combined, has_attachments


def _parse_received_at(headers: dict[str, str], internal_date_ms: Any) -> datetime | None:
    date_header = headers.get("date")
    if date_header:
        try:
            dt = parsedate_to_datetime(date_header)
            if dt.tzinfo is None:
                return dt.replace(tzinfo=UTC)
            return dt.astimezone(UTC)
        except (TypeError, ValueError):
            pass
    if internal_date_ms is not None:
        try:
            ms = int(internal_date_ms)
            return datetime.fromtimestamp(ms / 1000.0, tz=UTC)
        except (TypeError, ValueError):
            pass
    return None


def _split_recipients(value: str | None) -> list[str]:
    if not value:
        return []
    return [part.strip() for part in value.split(",") if part.strip()][:20]


def normalize_gmail_message(raw: dict[str, Any]) -> NormalizedGmailMessage:
    """Normalize raw Gmail `messages.get(format='full')` response deterministically."""
    external_id = str(raw.get("id") or "").strip()
    thread_id = str(raw.get("threadId") or "").strip() or None
    payload = raw.get("payload") if isinstance(raw.get("payload"), dict) else {}

    headers: dict[str, str] = {}
    for entry in payload.get("headers", []):
        if isinstance(entry, dict) and entry.get("name"):
            key = str(entry["name"]).strip().lower()
            headers[key] = str(entry.get("value") or "").strip()

    subject = (headers.get("subject") or "(No subject)")[:300]
    sender = headers.get("from") or "Unknown sender"
    recipients = _split_recipients(headers.get("to"))
    received_at = _parse_received_at(headers, raw.get("internalDate"))

    snippet = _collapse_excerpt(html.unescape(str(raw.get("snippet") or "")), limit=500)
    body_raw, has_attachments = _extract_body_and_attachments(payload)
    body_excerpt = _collapse_excerpt(body_raw or snippet)

    labels = [str(lbl) for lbl in raw.get("labelIds", []) if isinstance(lbl, str)]
    is_unread = "UNREAD" in labels
    html_url = f"https://mail.google.com/mail/u/0/#all/{thread_id or external_id}"
    history_id = str(raw["historyId"]) if raw.get("historyId") else None

    hash_payload = json.dumps(
        {
            "id": external_id,
            "subject": subject,
            "sender": sender,
            "recipients": recipients,
            "received_at": received_at.isoformat() if received_at else None,
            "excerpt": body_excerpt,
            "labels": sorted(labels),
        },
        sort_keys=True,
    )
    content_hash = hashlib.sha256(hash_payload.encode("utf-8")).hexdigest()

    return NormalizedGmailMessage(
        external_id=external_id,
        thread_id=thread_id,
        subject=subject,
        sender=sender,
        recipients=recipients,
        received_at=received_at,
        snippet=snippet,
        body_excerpt=body_excerpt,
        labels=labels,
        has_attachments=has_attachments,
        is_unread=is_unread,
        html_url=html_url,
        content_hash=content_hash,
        history_id=history_id,
    )
