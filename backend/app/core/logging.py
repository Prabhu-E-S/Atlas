"""Structured privacy-preserving logging and secret/PII redaction utilities."""

from __future__ import annotations

import logging
import re

_MAX_LOG_MESSAGE_CHARS = 2000

_REDACT_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"github_pat_[A-Za-z0-9_]{10,}"), "[REDACTED_GITHUB_PAT]"),
    (re.compile(r"gh[pousr]_[A-Za-z0-9]{10,}"), "[REDACTED_GITHUB_TOKEN]"),
    (re.compile(r"ya29\.[A-Za-z0-9_\-.]{10,}"), "[REDACTED_GOOGLE_TOKEN]"),
    (re.compile(r"AIza[0-9A-Za-z_\-]{16,}"), "[REDACTED_GOOGLE_KEY]"),
    (re.compile(r"(?i)(bearer\s+)[A-Za-z0-9_\-.~+/=]{8,}"), r"\1[REDACTED]"),
    (
        re.compile(
            r"(?i)((?:access_token|refresh_token|client_secret|api_key|token|password|secret)"
            r"\s*[=:]\s*)([^\s,;\"'&]+)"
        ),
        r"\1[REDACTED]",
    ),
    (re.compile(r"(postgresql(?:\+[a-z0-9_]+)?://[^:\s]+:)([^@\s]+)(@)"), r"\1[REDACTED]\3"),
)


def redact_sensitive_text(text: str) -> str:
    """Scrub tokens, credentials, and DB passwords from log strings and bound length."""
    cleaned = text
    for pattern, replacement in _REDACT_PATTERNS:
        cleaned = pattern.sub(replacement, cleaned)
    if len(cleaned) > _MAX_LOG_MESSAGE_CHARS:
        return f"{cleaned[:_MAX_LOG_MESSAGE_CHARS]}...[truncated]"
    return cleaned


class RedactingLogFilter(logging.Filter):
    """Logging filter that redacts credentials/tokens and bounds message length."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            rendered = record.getMessage()
        except Exception:
            rendered = str(record.msg)
        record.msg = redact_sensitive_text(rendered)
        record.args = ()
        return True


def configure_logging(*, app_env: str = "development") -> None:
    """Attach ATLAS redaction filter to root and uvicorn loggers without duplicating filters."""
    level = logging.INFO if app_env != "test" else logging.WARNING
    root = logging.getLogger()
    if not root.handlers:
        logging.basicConfig(
            level=level,
            format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
        )
    redactor = RedactingLogFilter()
    for logger_name in ("", "atlas", "uvicorn", "uvicorn.access", "uvicorn.error"):
        target = logging.getLogger(logger_name)
        if not any(isinstance(f, RedactingLogFilter) for f in target.filters):
            target.addFilter(redactor)
