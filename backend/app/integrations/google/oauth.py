"""Read-only Google OAuth 2.0 PKCE lifecycle & OS credential store integration."""

from __future__ import annotations

import base64
import hashlib
import json
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlencode, urlparse

import httpx
from fastapi import status
from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError

from app.core.config import Settings
from app.core.errors import AtlasAPIError, DatabaseUnavailableError
from app.database.engine import DatabaseManager
from app.database.models.integrations import (
    ExternalObjectMap,
    IntegrationConnection,
    ProposedTask,
)
from app.database.models.knowledge import CalendarEvent
from app.integrations.credentials import (
    CredentialStore,
    InMemoryCredentialBackend,
    mask_token_hint,
)
from app.schemas.google import (
    GoogleOAuthStartResponse,
    GoogleStatusResponse,
)

_GOOGLE_PROVIDER = "google"
_OAUTH_CLIENT_ACCOUNT = "google_oauth_client"
_OAUTH_TOKENS_ACCOUNT = "google_oauth_tokens"
_AUTH_MODE = "oauth_pkce_readonly"
_DEFAULT_REDIRECT_URI = "http://127.0.0.1:8000/api/v1/integrations/google/oauth/callback"
_PKCE_TTL = timedelta(minutes=15)
_STALE_THRESHOLD = timedelta(hours=24)

GOOGLE_READONLY_SCOPES: tuple[str, ...] = (
    "https://www.googleapis.com/auth/gmail.readonly",
    "https://www.googleapis.com/auth/calendar.readonly",
    "https://www.googleapis.com/auth/userinfo.email",
)
_ALLOWED_REQUEST_SCOPES = frozenset(GOOGLE_READONLY_SCOPES)

_PERMISSIONS_GUIDANCE: list[str] = [
    (
        "Read-only scopes strictly enforced: gmail.readonly, calendar.readonly, "
        "and userinfo.email only. Write/send/modify/delete scopes are blocked."
    ),
    (
        "Zero-cost local setup: create a free Google Cloud Desktop OAuth Client ID "
        "(₹0) and add your Gmail address as a Test User on the OAuth consent screen."
    ),
    (
        "Testing-mode warning: unverified Google OAuth apps in Testing mode issue "
        "refresh tokens that expire after 7 days; re-authorize in Settings when prompted."
    ),
    (
        "Loopback PKCE callback defaults to "
        "http://127.0.0.1:8000/api/v1/integrations/google/oauth/callback; "
        "tokens remain in OS Credential Manager only."
    ),
]


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _as_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


def validate_loopback_redirect_uri(redirect_uri: str | None) -> str:
    """Enforce RFC 8252 loopback redirect URIs bound strictly to localhost or 127.0.0.1."""
    if not redirect_uri or not redirect_uri.strip():
        return _DEFAULT_REDIRECT_URI
    cleaned = redirect_uri.strip()
    parsed = urlparse(cleaned)
    if parsed.scheme != "http" or parsed.hostname not in {"127.0.0.1", "localhost"}:
        raise AtlasAPIError(
            status_code=status.HTTP_400_BAD_REQUEST,
            code="google_redirect_uri_invalid",
            message=(
                "Google OAuth redirect_uri must be an http://127.0.0.1 or "
                "http://localhost loopback URI."
            ),
        )
    return cleaned


def validate_readonly_scopes(
    raw_scopes: list[str] | tuple[str, ...] | str | None,
    *,
    allow_openid_alias: bool = False,
) -> list[str]:
    """Validate that only Phase 11 read-only Google scopes are requested or granted."""
    if raw_scopes is None:
        return list(GOOGLE_READONLY_SCOPES)
    items: list[str] = []
    if isinstance(raw_scopes, str):
        items.extend(part.strip() for part in raw_scopes.split() if part.strip())
    else:
        for entry in raw_scopes:
            items.extend(part.strip() for part in str(entry).split() if part.strip())

    if not items:
        return list(GOOGLE_READONLY_SCOPES)

    normalized: list[str] = []
    forbidden: list[str] = []
    for scope in items:
        mapped = (
            "https://www.googleapis.com/auth/userinfo.email"
            if allow_openid_alias and scope == "email"
            else scope
        )
        if allow_openid_alias and mapped == "openid":
            continue
        if mapped not in _ALLOWED_REQUEST_SCOPES:
            forbidden.append(scope)
        elif mapped not in normalized:
            normalized.append(mapped)

    if forbidden:
        raise AtlasAPIError(
            status_code=status.HTTP_403_FORBIDDEN,
            code="google_scope_forbidden",
            message=(
                "Refused non-read-only Google OAuth scope(s): "
                f"{', '.join(forbidden)}. Only gmail.readonly, calendar.readonly, "
                "and userinfo.email are permitted."
            ),
        )
    if not any(
        s in normalized
        for s in (
            "https://www.googleapis.com/auth/gmail.readonly",
            "https://www.googleapis.com/auth/calendar.readonly",
        )
    ):
        raise AtlasAPIError(
            status_code=status.HTTP_400_BAD_REQUEST,
            code="google_scope_insufficient",
            message="At least one read-only Gmail or Google Calendar scope must be granted.",
        )
    return normalized


def _pkce_challenge(code_verifier: str) -> str:
    digest = hashlib.sha256(code_verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


@dataclass(slots=True)
class _PendingOAuthSession:
    state: str
    code_verifier: str
    redirect_uri: str
    scopes: list[str]
    created_at: datetime
    expires_at: datetime


@dataclass(slots=True)
class GoogleClientConfig:
    """In-memory view of saved OAuth client configuration (loaded from CredentialStore)."""

    client_id: str
    client_secret: str | None
    redirect_uri: str


@dataclass(slots=True)
class GoogleTokenBundle:
    """OAuth access/refresh token bundle loaded exclusively from CredentialStore."""

    access_token: str
    refresh_token: str | None
    expires_at: datetime
    scopes: list[str]
    account_email: str | None


class GoogleOAuthService:
    """Manages read-only Google OAuth 2.0 PKCE client setup, token exchange, and refresh."""

    def __init__(
        self,
        *,
        settings: Settings,
        db_manager: DatabaseManager,
        credential_store: CredentialStore | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._settings = settings
        self._db = db_manager
        if credential_store is not None:
            self._creds = credential_store
        elif settings.app_env == "test":
            self._creds = CredentialStore(
                data_dir=settings.data_dir,
                prefer_os_keyring=False,
                backend=InMemoryCredentialBackend(),
            )
        else:
            self._creds = CredentialStore(data_dir=settings.data_dir)
        self._transport = transport
        self._pending_flows: dict[str, _PendingOAuthSession] = {}

    def _client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            timeout=self._settings.google_timeout_seconds,
            transport=self._transport,
        )

    def _load_client_config(self) -> GoogleClientConfig | None:
        raw = self._creds.load(provider=_GOOGLE_PROVIDER, account=_OAUTH_CLIENT_ACCOUNT)
        if not raw:
            return None
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError:
            return None
        client_id = str(payload.get("client_id") or "").strip()
        if not client_id:
            return None
        secret_val = payload.get("client_secret")
        client_secret = str(secret_val).strip() if secret_val else None
        redirect_uri = validate_loopback_redirect_uri(payload.get("redirect_uri"))
        return GoogleClientConfig(
            client_id=client_id,
            client_secret=client_secret,
            redirect_uri=redirect_uri,
        )

    def _load_tokens(self) -> GoogleTokenBundle | None:
        raw = self._creds.load(provider=_GOOGLE_PROVIDER, account=_OAUTH_TOKENS_ACCOUNT)
        if not raw:
            return None
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError:
            return None
        access_token = str(payload.get("access_token") or "").strip()
        if not access_token:
            return None
        refresh_val = payload.get("refresh_token")
        refresh_token = str(refresh_val).strip() if refresh_val else None
        expires_raw = payload.get("expires_at")
        expires_at = _utc_now()
        if isinstance(expires_raw, str):
            try:
                expires_at = _as_utc(datetime.fromisoformat(expires_raw)) or _utc_now()
            except ValueError:
                expires_at = _utc_now()
        scopes = validate_readonly_scopes(payload.get("scopes"), allow_openid_alias=True)
        email_val = payload.get("account_email")
        return GoogleTokenBundle(
            access_token=access_token,
            refresh_token=refresh_token,
            expires_at=expires_at,
            scopes=scopes,
            account_email=str(email_val).strip() if email_val else None,
        )

    def _save_tokens(self, bundle: GoogleTokenBundle) -> str:
        payload = {
            "access_token": bundle.access_token,
            "refresh_token": bundle.refresh_token,
            "expires_at": bundle.expires_at.isoformat(),
            "scopes": bundle.scopes,
            "account_email": bundle.account_email,
        }
        ref, _backend = self._creds.save(
            provider=_GOOGLE_PROVIDER,
            account=_OAUTH_TOKENS_ACCOUNT,
            secret=json.dumps(payload),
        )
        return ref

    def save_client_config(
        self,
        *,
        client_id: str,
        client_secret: str | None = None,
        redirect_uri: str | None = None,
    ) -> GoogleStatusResponse:
        """Persist OAuth client credentials securely in OS Credential Manager."""
        cleaned_id = client_id.strip()
        if len(cleaned_id) < 10 or any(ch.isspace() for ch in cleaned_id):
            raise AtlasAPIError(
                status_code=status.HTTP_400_BAD_REQUEST,
                code="google_client_id_invalid",
                message="Google OAuth client_id must be a valid non-empty identifier.",
            )
        cleaned_secret = client_secret.strip() if client_secret and client_secret.strip() else None
        validated_redirect = validate_loopback_redirect_uri(redirect_uri)

        payload = {
            "client_id": cleaned_id,
            "client_secret": cleaned_secret,
            "redirect_uri": validated_redirect,
        }
        self._creds.save(
            provider=_GOOGLE_PROVIDER,
            account=_OAUTH_CLIENT_ACCOUNT,
            secret=json.dumps(payload),
        )
        return self.get_status()

    def _prune_expired_flows(self) -> None:
        now = _utc_now()
        expired = [key for key, flow in self._pending_flows.items() if flow.expires_at <= now]
        for key in expired:
            self._pending_flows.pop(key, None)

    def start_auth_flow(
        self,
        *,
        scopes: list[str] | None = None,
        redirect_uri: str | None = None,
    ) -> GoogleOAuthStartResponse:
        """Generate a read-only OAuth 2.0 PKCE authorization URL without exposing verifier."""
        config = self._load_client_config()
        if config is None:
            raise AtlasAPIError(
                status_code=status.HTTP_400_BAD_REQUEST,
                code="google_client_not_configured",
                message=(
                    "Configure a Google OAuth 2.0 Client ID first in Settings before "
                    "starting authorization."
                ),
            )
        validated_scopes = validate_readonly_scopes(scopes)
        effective_redirect = (
            validate_loopback_redirect_uri(redirect_uri)
            if redirect_uri
            else config.redirect_uri
        )
        self._prune_expired_flows()

        state = secrets.token_urlsafe(24)
        code_verifier = secrets.token_urlsafe(64)
        code_challenge = _pkce_challenge(code_verifier)
        now = _utc_now()
        expires_at = now + _PKCE_TTL

        self._pending_flows[state] = _PendingOAuthSession(
            state=state,
            code_verifier=code_verifier,
            redirect_uri=effective_redirect,
            scopes=validated_scopes,
            created_at=now,
            expires_at=expires_at,
        )

        params = {
            "client_id": config.client_id,
            "redirect_uri": effective_redirect,
            "response_type": "code",
            "scope": " ".join(validated_scopes),
            "code_challenge": code_challenge,
            "code_challenge_method": "S256",
            "state": state,
            "access_type": "offline",
            "prompt": "consent",
            "include_granted_scopes": "false",
        }
        sep = "&" if "?" in self._settings.google_oauth_auth_url else "?"
        auth_url = f"{self._settings.google_oauth_auth_url}{sep}{urlencode(params)}"
        return GoogleOAuthStartResponse(
            authorization_url=auth_url,
            state=state,
            redirect_uri=effective_redirect,
            scopes=validated_scopes,
            expires_at=expires_at,
        )

    async def exchange_code(
        self,
        *,
        code: str,
        state: str,
        redirect_uri: str | None = None,
    ) -> GoogleStatusResponse:
        """Exchange PKCE authorization code for strictly read-only Google tokens."""
        self._prune_expired_flows()
        pending = self._pending_flows.pop(state.strip(), None)
        if pending is None:
            raise AtlasAPIError(
                status_code=status.HTTP_400_BAD_REQUEST,
                code="google_oauth_state_invalid",
                message="Invalid or expired Google OAuth state parameter. Restart authorization.",
            )
        config = self._load_client_config()
        if config is None:
            raise AtlasAPIError(
                status_code=status.HTTP_400_BAD_REQUEST,
                code="google_client_not_configured",
                message="Google OAuth client configuration is missing.",
            )

        effective_redirect = (
            validate_loopback_redirect_uri(redirect_uri)
            if redirect_uri
            else pending.redirect_uri
        )
        form_data: dict[str, str] = {
            "grant_type": "authorization_code",
            "code": code.strip(),
            "code_verifier": pending.code_verifier,
            "client_id": config.client_id,
            "redirect_uri": effective_redirect,
        }
        if config.client_secret:
            form_data["client_secret"] = config.client_secret

        token_payload = await self._post_token_request(form_data, is_refresh=False)
        granted_scopes = validate_readonly_scopes(
            token_payload.get("scope") or pending.scopes,
            allow_openid_alias=True,
        )
        access_token = str(token_payload.get("access_token") or "").strip()
        if not access_token:
            raise AtlasAPIError(
                status_code=status.HTTP_502_BAD_GATEWAY,
                code="google_token_invalid",
                message="Google token endpoint did not return an access_token.",
            )
        refresh_token = str(token_payload.get("refresh_token") or "").strip() or None
        expires_in = int(token_payload.get("expires_in") or 3600)
        expires_at = _utc_now() + timedelta(seconds=max(60, expires_in))

        account_email = await self._fetch_account_email(access_token)
        bundle = GoogleTokenBundle(
            access_token=access_token,
            refresh_token=refresh_token,
            expires_at=expires_at,
            scopes=granted_scopes,
            account_email=account_email,
        )
        credential_ref = self._save_tokens(bundle)
        self._upsert_connection(
            status_value="connected",
            account_label=account_email,
            credential_ref=credential_ref,
            scopes=granted_scopes,
            last_validated_at=_utc_now(),
            last_error=None,
            extra_metadata={
                "redirect_uri": effective_redirect,
                "token_expires_at": expires_at.isoformat(),
                "has_refresh_token": refresh_token is not None,
            },
        )
        return self.get_status()

    async def get_valid_access_token(
        self,
        *,
        force_refresh: bool = False,
        required_scope: str | None = None,
    ) -> str:
        """Return a valid read-only access token, refreshing automatically when needed."""
        bundle = self._load_tokens()
        if bundle is None:
            raise AtlasAPIError(
                status_code=status.HTTP_400_BAD_REQUEST,
                code="google_not_connected",
                message="Google is not connected. Authorize Google in Settings first.",
            )
        if required_scope and required_scope not in bundle.scopes:
            raise AtlasAPIError(
                status_code=status.HTTP_403_FORBIDDEN,
                code="google_scope_insufficient",
                message=(
                    f"Connected Google token lacks required read-only scope: {required_scope}."
                ),
            )

        now = _utc_now()
        needs_refresh = force_refresh or bundle.expires_at <= (now + timedelta(seconds=60))
        if not needs_refresh:
            return bundle.access_token

        if not bundle.refresh_token:
            self._mark_connection_error(
                "Google access token expired and no refresh token was issued. Re-authorize."
            )
            raise AtlasAPIError(
                status_code=status.HTTP_401_UNAUTHORIZED,
                code="google_token_expired",
                message=(
                    "Google access token expired and no refresh token is available. "
                    "Re-authorize Google in Settings."
                ),
            )

        config = self._load_client_config()
        if config is None:
            raise AtlasAPIError(
                status_code=status.HTTP_400_BAD_REQUEST,
                code="google_client_not_configured",
                message="Google OAuth client configuration is missing.",
            )

        form_data: dict[str, str] = {
            "grant_type": "refresh_token",
            "refresh_token": bundle.refresh_token,
            "client_id": config.client_id,
        }
        if config.client_secret:
            form_data["client_secret"] = config.client_secret

        token_payload = await self._post_token_request(form_data, is_refresh=True)
        refreshed_scopes = (
            validate_readonly_scopes(token_payload.get("scope"), allow_openid_alias=True)
            if token_payload.get("scope")
            else bundle.scopes
        )
        new_access_token = str(token_payload.get("access_token") or "").strip()
        if not new_access_token:
            raise AtlasAPIError(
                status_code=status.HTTP_502_BAD_GATEWAY,
                code="google_token_invalid",
                message="Google refresh response omitted access_token.",
            )
        new_refresh = str(token_payload.get("refresh_token") or "").strip() or bundle.refresh_token
        expires_in = int(token_payload.get("expires_in") or 3600)
        new_expires_at = _utc_now() + timedelta(seconds=max(60, expires_in))

        updated = GoogleTokenBundle(
            access_token=new_access_token,
            refresh_token=new_refresh,
            expires_at=new_expires_at,
            scopes=refreshed_scopes,
            account_email=bundle.account_email,
        )
        credential_ref = self._save_tokens(updated)
        self._upsert_connection(
            status_value="connected",
            account_label=updated.account_email,
            credential_ref=credential_ref,
            scopes=refreshed_scopes,
            last_validated_at=_utc_now(),
            last_error=None,
            extra_metadata={"token_expires_at": new_expires_at.isoformat()},
        )
        return new_access_token

    async def disconnect(self, *, clear_client_config: bool = False) -> GoogleStatusResponse:
        """Revoke Google token (best effort) and delete local OAuth credentials cleanly."""
        bundle = self._load_tokens()
        token_to_revoke = (
            (bundle.refresh_token or bundle.access_token) if bundle is not None else None
        )
        if token_to_revoke:
            try:
                async with self._client() as client:
                    await client.post(
                        self._settings.google_oauth_revoke_url,
                        data={"token": token_to_revoke},
                    )
            except httpx.HTTPError:
                pass

        self._creds.delete(provider=_GOOGLE_PROVIDER, account=_OAUTH_TOKENS_ACCOUNT)
        if clear_client_config:
            self._creds.delete(provider=_GOOGLE_PROVIDER, account=_OAUTH_CLIENT_ACCOUNT)

        self._upsert_connection(
            status_value="disconnected",
            account_label=None,
            credential_ref=None,
            scopes=[],
            last_validated_at=None,
            last_error=None,
            clear_metadata=True,
        )
        return self.get_status()

    def get_status(self) -> GoogleStatusResponse:
        """Return safe non-secret Google OAuth connection & sync cursor summary."""
        config = self._load_client_config()
        bundle = self._load_tokens()
        cred_summary = self._creds.summarize(
            provider=_GOOGLE_PROVIDER,
            account=_OAUTH_TOKENS_ACCOUNT,
        )

        conn: IntegrationConnection | None = None
        synced_email_count = 0
        synced_event_count = 0
        pending_proposed_count = 0

        try:
            with self._db.session_scope() as session:
                conn = session.scalar(
                    select(IntegrationConnection).where(
                        IntegrationConnection.provider == _GOOGLE_PROVIDER
                    )
                )
                synced_email_count = int(
                    session.scalar(
                        select(func.count(ExternalObjectMap.id)).where(
                            ExternalObjectMap.provider == _GOOGLE_PROVIDER,
                            ExternalObjectMap.object_type == "gmail_message",
                        )
                    )
                    or 0
                )
                synced_event_count = int(
                    session.scalar(
                        select(func.count(CalendarEvent.id)).where(
                            CalendarEvent.external_id.is_not(None)
                        )
                    )
                    or 0
                )
                pending_proposed_count = int(
                    session.scalar(
                        select(func.count(ProposedTask.id)).where(
                            ProposedTask.status == "pending"
                        )
                    )
                    or 0
                )
        except SQLAlchemyError as exc:
            raise DatabaseUnavailableError(str(exc)) from exc

        connected = bundle is not None and (conn is None or conn.status != "disconnected")
        last_synced = _as_utc(conn.last_synced_at) if conn else None
        stale = bool(connected and last_synced and (_utc_now() - last_synced) > _STALE_THRESHOLD)
        status_val: Any = conn.status if conn is not None else "disconnected"
        if not connected:
            status_val = "error" if (conn and conn.status == "error") else "disconnected"
        elif status_val == "connected" and stale:
            status_val = "stale"

        meta = dict(conn.metadata_json or {}) if conn and conn.metadata_json else {}
        return GoogleStatusResponse(
            connected=connected,
            status=status_val,
            client_configured=config is not None,
            client_id_hint=mask_token_hint(config.client_id) if config else None,
            redirect_uri=config.redirect_uri if config else _DEFAULT_REDIRECT_URI,
            account_email=(
                (conn.account_label if conn and conn.account_label else None)
                or (bundle.account_email if bundle else None)
            ),
            auth_mode=_AUTH_MODE,
            credential_hint=cred_summary.masked_hint if bundle else None,
            credential_backend=cred_summary.backend,
            granted_scopes=bundle.scopes if bundle else [],
            token_expires_at=bundle.expires_at if bundle else None,
            gmail_cursor_present=bool(meta.get("gmail_history_id")),
            calendar_cursor_present=bool(meta.get("calendar_sync_token")),
            synced_email_count=synced_email_count,
            synced_event_count=synced_event_count,
            pending_proposed_task_count=pending_proposed_count,
            stale=stale,
            last_validated_at=_as_utc(conn.last_validated_at) if conn else None,
            last_synced_at=last_synced,
            last_error=conn.last_error if conn else None,
            permissions_guidance=_PERMISSIONS_GUIDANCE,
        )

    def get_sync_cursors(self) -> tuple[str | None, str | None]:
        """Return stored Gmail historyId and Calendar syncToken cursors."""
        with self._db.session_scope() as session:
            conn = session.scalar(
                select(IntegrationConnection).where(
                    IntegrationConnection.provider == _GOOGLE_PROVIDER
                )
            )
            if conn is None or not conn.metadata_json:
                return None, None
            meta = conn.metadata_json
            return (
                str(meta["gmail_history_id"]) if meta.get("gmail_history_id") else None,
                str(meta["calendar_sync_token"]) if meta.get("calendar_sync_token") else None,
            )

    def update_sync_metadata(
        self,
        *,
        gmail_history_id: str | None = None,
        clear_gmail_cursor: bool = False,
        gmail_filter_version: str | None = None,
        calendar_sync_token: str | None = None,
        clear_calendar_cursor: bool = False,
        last_synced_at: datetime | None = None,
        last_error: str | None = None,
        mark_error: bool = False,
    ) -> IntegrationConnection | None:
        """Update non-secret Gmail/Calendar cursors and timestamps on IntegrationConnection."""
        with self._db.session_scope() as session:
            conn = session.scalar(
                select(IntegrationConnection).where(
                    IntegrationConnection.provider == _GOOGLE_PROVIDER
                )
            )
            if conn is None:
                return None
            meta = dict(conn.metadata_json or {})
            if clear_gmail_cursor:
                meta.pop("gmail_history_id", None)
            elif gmail_history_id is not None:
                meta["gmail_history_id"] = gmail_history_id
            if gmail_filter_version is not None:
                meta["gmail_filter_version"] = gmail_filter_version
            if clear_calendar_cursor:
                meta.pop("calendar_sync_token", None)
            elif calendar_sync_token is not None:
                meta["calendar_sync_token"] = calendar_sync_token
            conn.metadata_json = meta
            if last_synced_at is not None:
                conn.last_synced_at = last_synced_at
            conn.last_error = last_error
            if mark_error:
                conn.status = "error"
            elif self._load_tokens() is not None and conn.status in {"error", "stale"}:
                conn.status = "connected"
            session.flush()
            return conn

    def ensure_connection_row(self) -> IntegrationConnection:
        """Return existing or newly initialized IntegrationConnection for Google."""
        with self._db.session_scope() as session:
            conn = session.scalar(
                select(IntegrationConnection).where(
                    IntegrationConnection.provider == _GOOGLE_PROVIDER
                )
            )
            if conn is None:
                bundle = self._load_tokens()
                conn = IntegrationConnection(
                    provider=_GOOGLE_PROVIDER,
                    account_label=bundle.account_email if bundle else None,
                    auth_mode=_AUTH_MODE,
                    status="connected" if bundle else "disconnected",
                    selected_scopes_json=bundle.scopes if bundle else [],
                    metadata_json={},
                )
                session.add(conn)
                session.flush()
            return conn

    async def _post_token_request(
        self,
        form_data: dict[str, str],
        *,
        is_refresh: bool,
    ) -> dict[str, Any]:
        try:
            async with self._client() as client:
                response = await client.post(
                    self._settings.google_oauth_token_url,
                    data=form_data,
                )
        except httpx.TimeoutException as exc:
            raise AtlasAPIError(
                status_code=status.HTTP_504_GATEWAY_TIMEOUT,
                code="google_network_timeout",
                message="Timed out contacting Google OAuth token endpoint.",
            ) from exc
        except httpx.RequestError as exc:
            raise AtlasAPIError(
                status_code=status.HTTP_502_BAD_GATEWAY,
                code="google_network_error",
                message=f"Could not reach Google OAuth token endpoint: {exc}",
            ) from exc

        payload: dict[str, Any] = {}
        try:
            parsed = response.json()
            if isinstance(parsed, dict):
                payload = parsed
        except ValueError:
            payload = {}

        if response.status_code >= 400:
            err_name = str(payload.get("error") or "oauth_error")
            err_desc = str(
                payload.get("error_description") or response.reason_phrase or "OAuth error"
            )
            if is_refresh and err_name == "invalid_grant":
                self._mark_connection_error(
                    "Google refresh token expired or revoked (invalid_grant). "
                    "Testing-mode refresh tokens expire after 7 days; re-authorize in Settings."
                )
                raise AtlasAPIError(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    code="google_token_revoked",
                    message=(
                        "Google refresh token was revoked or expired (invalid_grant). "
                        "Re-authorize Google in Settings."
                    ),
                )
            raise AtlasAPIError(
                status_code=status.HTTP_400_BAD_REQUEST,
                code="google_oauth_failed",
                message=f"Google OAuth rejected request ({err_name}): {err_desc}",
            )
        return payload

    async def _fetch_account_email(self, access_token: str) -> str | None:
        base = self._settings.google_api_base_url.rstrip("/")
        userinfo_url = f"{base}/oauth2/v2/userinfo"
        try:
            async with self._client() as client:
                resp = await client.get(
                    userinfo_url,
                    headers={"Authorization": f"Bearer {access_token}"},
                )
            if resp.status_code == 200:
                data = resp.json()
                if isinstance(data, dict) and data.get("email"):
                    return str(data["email"]).strip()
        except (httpx.HTTPError, ValueError):
            return None
        return None

    def _mark_connection_error(self, message: str) -> None:
        self._upsert_connection(
            status_value="error",
            account_label=None,
            credential_ref=None,
            scopes=[],
            last_validated_at=None,
            last_error=message,
            preserve_identity=True,
        )

    def _upsert_connection(
        self,
        *,
        status_value: str,
        account_label: str | None,
        credential_ref: str | None,
        scopes: list[str],
        last_validated_at: datetime | None,
        last_error: str | None,
        extra_metadata: dict[str, Any] | None = None,
        clear_metadata: bool = False,
        preserve_identity: bool = False,
    ) -> None:
        try:
            with self._db.session_scope() as session:
                conn = session.scalar(
                    select(IntegrationConnection).where(
                        IntegrationConnection.provider == _GOOGLE_PROVIDER
                    )
                )
                if conn is None:
                    conn = IntegrationConnection(
                        provider=_GOOGLE_PROVIDER,
                        auth_mode=_AUTH_MODE,
                        status=status_value,
                        metadata_json={},
                    )
                    session.add(conn)

                conn.auth_mode = _AUTH_MODE
                conn.status = status_value
                conn.last_error = last_error
                if not preserve_identity:
                    conn.account_label = account_label
                    conn.credential_ref = credential_ref
                    conn.selected_scopes_json = list(scopes)
                    conn.last_validated_at = last_validated_at
                if clear_metadata:
                    conn.metadata_json = {}
                elif extra_metadata:
                    merged = dict(conn.metadata_json or {})
                    merged.update(extra_metadata)
                    conn.metadata_json = merged
        except SQLAlchemyError as exc:
            raise DatabaseUnavailableError(str(exc)) from exc
