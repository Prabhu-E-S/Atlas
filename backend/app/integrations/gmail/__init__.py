"""Read-only Gmail integration package."""

from app.integrations.gmail.client import GmailClient, GmailClientError
from app.integrations.gmail.normalizers import NormalizedGmailMessage, normalize_gmail_message

__all__ = [
    "GmailClient",
    "GmailClientError",
    "NormalizedGmailMessage",
    "normalize_gmail_message",
]
