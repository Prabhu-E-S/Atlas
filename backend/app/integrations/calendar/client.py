"""Strictly read-only Google Calendar REST API v3 client (GET requests only)."""

from __future__ import annotations

from datetime import datetime
from typing import Any

import httpx


class GoogleCalendarClientError(Exception):
    """Typed failure from Google Calendar read-only REST calls."""

    def __init__(
        self,
        *,
        status_code: int,
        error_code: str,
        message: str,
        retry_after: int | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.error_code = error_code
        self.message = message
        self.retry_after = retry_after


class GoogleCalendarClient:
    """Thin GET-only Google Calendar API v3 client enforcing read-only access."""

    def __init__(
        self,
        *,
        base_url: str,
        timeout_seconds: float = 15.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._timeout = timeout_seconds
        self._transport = transport

    async def _get(
        self,
        path: str,
        access_token: str,
        params: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        url = f"{self._base_url}{path}"
        headers = {
            "Authorization": f"Bearer {access_token}",
            "Accept": "application/json",
        }
        try:
            async with httpx.AsyncClient(
                timeout=self._timeout,
                transport=self._transport,
            ) as client:
                response = await client.get(url, headers=headers, params=params)
        except httpx.TimeoutException as exc:
            raise GoogleCalendarClientError(
                status_code=504,
                error_code="CALENDAR_TIMEOUT",
                message=f"Timed out reading Google Calendar endpoint {path}.",
            ) from exc
        except httpx.RequestError as exc:
            raise GoogleCalendarClientError(
                status_code=502,
                error_code="CALENDAR_NETWORK_ERROR",
                message=f"Network error contacting Google Calendar endpoint {path}: {exc}",
            ) from exc

        payload: dict[str, Any] = {}
        try:
            parsed = response.json()
            if isinstance(parsed, dict):
                payload = parsed
        except ValueError:
            payload = {}

        if response.status_code == 401:
            raise GoogleCalendarClientError(
                status_code=401,
                error_code="CALENDAR_UNAUTHORIZED",
                message="Google Calendar access token rejected (401 Unauthorized).",
            )
        if response.status_code == 410:
            raise GoogleCalendarClientError(
                status_code=410,
                error_code="CALENDAR_SYNC_TOKEN_EXPIRED",
                message="Google Calendar syncToken expired (410 Gone); full resync required.",
            )
        if response.status_code in {403, 429}:
            retry_raw = response.headers.get("Retry-After")
            retry_after = int(retry_raw) if retry_raw and retry_raw.isdigit() else None
            err_msg = str(payload.get("error", {}).get("message") or response.reason_phrase)
            reasons = [
                str(item.get("reason") or "")
                for item in payload.get("error", {}).get("errors", [])
                if isinstance(item, dict)
            ]
            is_quota = response.status_code == 429 or any(
                r in {"rateLimitExceeded", "userRateLimitExceeded", "quotaExceeded"}
                for r in reasons
            )
            raise GoogleCalendarClientError(
                status_code=response.status_code,
                error_code="CALENDAR_RATE_LIMITED" if is_quota else "CALENDAR_FORBIDDEN",
                message=f"Google Calendar API rejected read request: {err_msg}",
                retry_after=retry_after,
            )
        if response.status_code >= 400:
            err_msg = str(payload.get("error", {}).get("message") or response.reason_phrase)
            raise GoogleCalendarClientError(
                status_code=response.status_code,
                error_code="CALENDAR_API_ERROR",
                message=f"Google Calendar API returned HTTP {response.status_code}: {err_msg}",
            )
        return payload

    async def list_events(
        self,
        access_token: str,
        *,
        calendar_id: str = "primary",
        time_min: datetime | None = None,
        time_max: datetime | None = None,
        sync_token: str | None = None,
        max_pages: int = 10,
    ) -> tuple[list[dict[str, Any]], str | None, str | None]:
        """Page through primary calendar events (supports initial window or syncToken)."""
        items: list[dict[str, Any]] = []
        page_token: str | None = None
        next_sync_token: str | None = None
        calendar_timezone: str | None = None
        pages = 0

        while pages < max_pages:
            params: dict[str, Any] = {"maxResults": 100, "showDeleted": "true"}
            if sync_token:
                # Google Calendar API v3 forbids combining syncToken with timeMin/timeMax.
                params["syncToken"] = sync_token
            else:
                if time_min is not None:
                    params["timeMin"] = time_min.isoformat()
                if time_max is not None:
                    params["timeMax"] = time_max.isoformat()
            if page_token:
                params["pageToken"] = page_token

            data = await self._get(
                f"/calendar/v3/calendars/{calendar_id}/events",
                access_token,
                params=params,
            )
            if not calendar_timezone and data.get("timeZone"):
                calendar_timezone = str(data["timeZone"])
            for entry in data.get("items", []):
                if isinstance(entry, dict):
                    items.append(entry)
            if data.get("nextSyncToken"):
                next_sync_token = str(data["nextSyncToken"])
            page_token = data.get("nextPageToken")
            pages += 1
            if not page_token:
                break

        return items, next_sync_token, calendar_timezone
