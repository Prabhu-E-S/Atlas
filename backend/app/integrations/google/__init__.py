"""Google read-only integration package (OAuth 2.0 PKCE)."""

from app.integrations.google.oauth import (
    GOOGLE_READONLY_SCOPES,
    GoogleOAuthService,
    validate_readonly_scopes,
)

__all__ = [
    "GOOGLE_READONLY_SCOPES",
    "GoogleOAuthService",
    "validate_readonly_scopes",
]
