"""Versioned /api/v1/integrations/google endpoints (strictly read-only)."""

from __future__ import annotations

import html
from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from fastapi.responses import HTMLResponse

from app.api.deps import (
    get_action_extraction_service,
    get_gmail_sync_service,
    get_google_calendar_sync_service,
    get_google_oauth_service,
)
from app.core.errors import AtlasAPIError
from app.integrations.calendar.sync import GoogleCalendarSyncService
from app.integrations.gmail.sync import GmailSyncService
from app.integrations.google.oauth import GoogleOAuthService
from app.schemas.google import (
    ConfirmProposedTaskRequest,
    GoogleCalendarEventListResponse,
    GoogleCalendarEventRecord,
    GoogleClientConfigRequest,
    GoogleDisconnectRequest,
    GoogleEmailListResponse,
    GoogleEmailMessageRecord,
    GoogleOAuthCallbackRequest,
    GoogleOAuthStartRequest,
    GoogleOAuthStartResponse,
    GoogleStatusResponse,
    GoogleSyncExecutionResponse,
    GoogleSyncRequest,
    GoogleSyncRunRecord,
    LinkProjectRequest,
    ProposedTaskListResponse,
    ProposedTaskRecord,
)
from app.services.action_extraction import ActionExtractionService

router = APIRouter(prefix="/integrations/google", tags=["integrations"])


@router.get("/status", response_model=GoogleStatusResponse)
def get_google_status(
    oauth_service: GoogleOAuthService = Depends(get_google_oauth_service),  # noqa: B008
) -> GoogleStatusResponse:
    """Return non-sensitive Google OAuth readiness, granted read-only scopes, and freshness."""
    return oauth_service.get_status()


@router.post("/config", response_model=GoogleStatusResponse)
def configure_google_client(
    payload: GoogleClientConfigRequest,
    oauth_service: GoogleOAuthService = Depends(get_google_oauth_service),  # noqa: B008
) -> GoogleStatusResponse:
    """Store Google OAuth client configuration inside OS Credential Manager."""
    return oauth_service.save_client_config(
        client_id=payload.client_id,
        client_secret=payload.client_secret,
        redirect_uri=payload.redirect_uri,
    )


@router.post("/oauth/start", response_model=GoogleOAuthStartResponse)
def start_google_oauth(
    payload: GoogleOAuthStartRequest | None = None,
    oauth_service: GoogleOAuthService = Depends(get_google_oauth_service),  # noqa: B008
) -> GoogleOAuthStartResponse:
    """Start read-only OAuth 2.0 PKCE authorization flow."""
    return oauth_service.start_auth_flow(
        scopes=payload.scopes if payload else None,
        redirect_uri=payload.redirect_uri if payload else None,
    )


@router.post("/oauth/callback", response_model=GoogleStatusResponse)
async def finish_google_oauth_post(
    payload: GoogleOAuthCallbackRequest,
    oauth_service: GoogleOAuthService = Depends(get_google_oauth_service),  # noqa: B008
) -> GoogleStatusResponse:
    """Exchange Google authorization code and PKCE verifier for read-only OAuth tokens."""
    return await oauth_service.exchange_code(
        code=payload.code,
        state=payload.state,
        redirect_uri=payload.redirect_uri,
    )


@router.get("/oauth/callback", response_class=HTMLResponse)
async def finish_google_oauth_loopback(
    code: str | None = Query(default=None),
    state: str | None = Query(default=None),
    error: str | None = Query(default=None),
    oauth_service: GoogleOAuthService = Depends(get_google_oauth_service),  # noqa: B008
) -> HTMLResponse:
    """Loopback browser redirect handler finishing PKCE exchange without exposing tokens."""
    if error:
        safe_err = html.escape(error)
        return HTMLResponse(
            content=(
                "<html><body style='font-family:sans-serif;padding:24px;"
                "background:#111;color:#eee'>"
                f"<h2>Google Authorization Cancelled</h2><p>Reason: {safe_err}</p>"
                "<p>You may close this tab and return to ATLAS Settings.</p></body></html>"
            ),
            status_code=400,
        )
    if not code or not state:
        return HTMLResponse(
            content=(
                "<html><body style='font-family:sans-serif;padding:24px;"
                "background:#111;color:#eee'>"
                "<h2>Missing OAuth Parameters</h2>"
                "<p>Both code and state query parameters are required.</p></body></html>"
            ),
            status_code=400,
        )
    try:
        status_resp = await oauth_service.exchange_code(code=code, state=state)
    except AtlasAPIError as exc:
        safe_msg = html.escape(exc.message)
        return HTMLResponse(
            content=(
                "<html><body style='font-family:sans-serif;padding:24px;"
                "background:#111;color:#eee'>"
                f"<h2>Google Authorization Failed</h2><p>{safe_msg}</p>"
                "<p>Return to ATLAS Settings to retry.</p></body></html>"
            ),
            status_code=exc.status_code,
        )

    safe_email = html.escape(status_resp.account_email or "Google account")
    return HTMLResponse(
        content=(
            "<html><body style='font-family:sans-serif;padding:24px;"
            "background:#111;color:#eee'>"
            "<h2>Google Read-Only Connected</h2>"
            f"<p>Authorized {safe_email} with read-only Gmail &amp; Calendar scopes.</p>"
            "<p>Tokens are stored securely in OS Credential Manager. "
            "You can close this window and click Refresh Status in ATLAS Settings.</p>"
            "</body></html>"
        ),
        status_code=200,
    )


@router.post("/disconnect", response_model=GoogleStatusResponse)
async def disconnect_google(
    payload: GoogleDisconnectRequest | None = None,
    oauth_service: GoogleOAuthService = Depends(get_google_oauth_service),  # noqa: B008
) -> GoogleStatusResponse:
    """Revoke Google tokens (best effort) and delete stored credentials cleanly."""
    return await oauth_service.disconnect(
        clear_client_config=payload.clear_client_config if payload else False
    )


@router.post("/sync", response_model=GoogleSyncExecutionResponse)
async def sync_google_sources(
    payload: GoogleSyncRequest | None = None,
    oauth_service: GoogleOAuthService = Depends(get_google_oauth_service),  # noqa: B008
    gmail_service: GmailSyncService = Depends(get_gmail_sync_service),  # noqa: B008
    calendar_service: GoogleCalendarSyncService = Depends(  # noqa: B008
        get_google_calendar_sync_service
    ),
) -> GoogleSyncExecutionResponse:
    """Synchronize read-only Gmail messages and/or Google Calendar events."""
    req = payload or GoogleSyncRequest()
    runs: list[GoogleSyncRunRecord] = []
    warnings: list[str] = []
    proposed_created = 0

    if req.sync_gmail:
        gmail_run, created_count, gmail_warnings = await gmail_service.sync(
            full_resync=req.full_resync,
            max_messages=req.max_messages,
        )
        runs.append(gmail_run)
        proposed_created += created_count
        warnings.extend(gmail_warnings)

    if req.sync_calendar:
        cal_run, cal_warnings = await calendar_service.sync(
            full_resync=req.full_resync,
        )
        runs.append(cal_run)
        warnings.extend(cal_warnings)

    latest_status = oauth_service.get_status()
    return GoogleSyncExecutionResponse(
        status=latest_status,
        runs=runs,
        proposed_tasks_created=proposed_created,
        warnings=warnings,
    )


@router.get("/messages", response_model=GoogleEmailListResponse)
def list_gmail_messages(
    project_id: Annotated[UUID | None, Query()] = None,
    query: str | None = Query(default=None, max_length=200),
    limit: int = Query(default=40, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    gmail_service: GmailSyncService = Depends(get_gmail_sync_service),  # noqa: B008
) -> GoogleEmailListResponse:
    """List synced read-only Gmail messages stored in ATLAS."""
    return gmail_service.list_messages(
        project_id=project_id,
        query=query,
        limit=limit,
        offset=offset,
    )


@router.put("/messages/{source_record_id}/project", response_model=GoogleEmailMessageRecord)
def link_gmail_message_to_project(
    source_record_id: UUID,
    payload: LinkProjectRequest,
    action_service: ActionExtractionService = Depends(  # noqa: B008
        get_action_extraction_service
    ),
) -> GoogleEmailMessageRecord:
    """Explicitly link a synced Gmail message to an ATLAS Project."""
    return action_service.link_email_to_project(
        source_record_id=source_record_id,
        project_id=payload.project_id,
    )


@router.get("/proposed-tasks", response_model=ProposedTaskListResponse)
def list_proposed_tasks(
    status_filter: str = Query(default="pending"),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    action_service: ActionExtractionService = Depends(  # noqa: B008
        get_action_extraction_service
    ),
) -> ProposedTaskListResponse:
    """List evidence-linked candidate tasks extracted from Gmail."""
    return action_service.list_proposed_tasks(
        status_filter=status_filter,
        limit=limit,
        offset=offset,
    )


@router.post("/proposed-tasks/{proposed_task_id}/confirm", response_model=ProposedTaskRecord)
def confirm_proposed_task(
    proposed_task_id: UUID,
    payload: ConfirmProposedTaskRequest | None = None,
    action_service: ActionExtractionService = Depends(  # noqa: B008
        get_action_extraction_service
    ),
) -> ProposedTaskRecord:
    """Explicitly confirm a proposed email task into a canonical ATLAS Task with EvidenceLink."""
    return action_service.confirm_proposed_task(
        proposed_task_id=proposed_task_id,
        payload=payload or ConfirmProposedTaskRequest(),
    )


@router.post("/proposed-tasks/{proposed_task_id}/dismiss", response_model=ProposedTaskRecord)
def dismiss_proposed_task(
    proposed_task_id: UUID,
    action_service: ActionExtractionService = Depends(  # noqa: B008
        get_action_extraction_service
    ),
) -> ProposedTaskRecord:
    """Dismiss a candidate task proposal so it stays out of canonical tasks."""
    return action_service.dismiss_proposed_task(proposed_task_id=proposed_task_id)


@router.get("/calendar/events", response_model=GoogleCalendarEventListResponse)
def list_calendar_events(
    start_after: Annotated[datetime | None, Query()] = None,
    end_before: Annotated[datetime | None, Query()] = None,
    project_id: Annotated[UUID | None, Query()] = None,
    include_cancelled: bool = Query(default=False),
    limit: int = Query(default=100, ge=1, le=200),
    calendar_service: GoogleCalendarSyncService = Depends(  # noqa: B008
        get_google_calendar_sync_service
    ),
) -> GoogleCalendarEventListResponse:
    """List synced Google Calendar events ordered chronologically with overlap flags."""
    return calendar_service.list_events(
        start_after=start_after,
        end_before=end_before,
        project_id=project_id,
        include_cancelled=include_cancelled,
        limit=limit,
    )


@router.put("/calendar/events/{event_id}/project", response_model=GoogleCalendarEventRecord)
def link_calendar_event_to_project(
    event_id: UUID,
    payload: LinkProjectRequest,
    action_service: ActionExtractionService = Depends(  # noqa: B008
        get_action_extraction_service
    ),
) -> GoogleCalendarEventRecord:
    """Explicitly link a synced calendar event to an ATLAS Project."""
    return action_service.link_event_to_project(
        event_id=event_id,
        project_id=payload.project_id,
    )
