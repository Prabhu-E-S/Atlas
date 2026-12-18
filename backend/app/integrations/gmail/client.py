"""Strictly read-only Gmail REST API v1 client (GET requests only)."""

from __future__ import annotations

from typing import Any

import httpx

from app.integrations.gmail.normalizers import (
    EXCLUDED_GMAIL_LABELS,
    is_primary_inbox_labels,
)


class GmailClientError(Exception):
    """Typed failure from Gmail read-only REST calls."""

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


class GmailClient:
    """Thin GET-only Gmail API v1 client enforcing read-only access."""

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
            raise GmailClientError(
                status_code=504,
                error_code="GMAIL_TIMEOUT",
                message=f"Timed out reading Gmail endpoint {path}.",
            ) from exc
        except httpx.RequestError as exc:
            raise GmailClientError(
                status_code=502,
                error_code="GMAIL_NETWORK_ERROR",
                message=f"Network error contacting Gmail endpoint {path}: {exc}",
            ) from exc

        payload: dict[str, Any] = {}
        try:
            parsed = response.json()
            if isinstance(parsed, dict):
                payload = parsed
        except ValueError:
            payload = {}

        if response.status_code == 401:
            raise GmailClientError(
                status_code=401,
                error_code="GMAIL_UNAUTHORIZED",
                message="Gmail access token rejected (401 Unauthorized).",
            )
        if response.status_code == 404:
            raise GmailClientError(
                status_code=404,
                error_code="GMAIL_NOT_FOUND",
                message=str(payload.get("error", {}).get("message") or "Gmail resource not found."),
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
            raise GmailClientError(
                status_code=response.status_code,
                error_code="GMAIL_RATE_LIMITED" if is_quota else "GMAIL_FORBIDDEN",
                message=f"Gmail API rejected read request: {err_msg}",
                retry_after=retry_after,
            )
        if response.status_code >= 400:
            err_msg = str(payload.get("error", {}).get("message") or response.reason_phrase)
            raise GmailClientError(
                status_code=response.status_code,
                error_code="GMAIL_API_ERROR",
                message=f"Gmail API returned HTTP {response.status_code}: {err_msg}",
            )
        return payload

    async def get_profile(self, access_token: str) -> dict[str, Any]:
        """Fetch Gmail profile (`emailAddress`, `historyId`) read-only."""
        return await self._get("/gmail/v1/users/me/profile", access_token)

    async def list_message_ids(
        self,
        access_token: str,
        *,
        query: str | None = None,
        max_results: int = 30,
    ) -> list[str]:
        """Page through bounded Gmail message IDs matching optional read-only query."""
        ids: list[str] = []
        seen: set[str] = set()
        page_token: str | None = None
        remaining = max(1, max_results)

        while remaining > 0:
            params: dict[str, Any] = {"maxResults": min(50, remaining)}
            if query:
                params["q"] = query
            if page_token:
                params["pageToken"] = page_token
            data = await self._get("/gmail/v1/users/me/messages", access_token, params=params)
            for item in data.get("messages", []):
                if isinstance(item, dict) and item.get("id"):
                    msg_id = str(item["id"])
                    if msg_id not in seen:
                        seen.add(msg_id)
                        ids.append(msg_id)
                        remaining -= 1
                        if remaining <= 0:
                            break
            page_token = data.get("nextPageToken")
            if not page_token:
                break
        return ids

    async def list_history_changes(
        self,
        access_token: str,
        *,
        start_history_id: str,
        max_results: int = 100,
    ) -> tuple[list[str], set[str], str | None]:
        """Fetch added primary message IDs, deleted/trashed/removed IDs, and latest historyId."""
        upsert_ids: list[str] = []
        seen_upserts: set[str] = set()
        remove_ids: set[str] = set()
        page_token: str | None = None
        latest_history_id: str | None = start_history_id

        while len(upsert_ids) < max_results:
            params: dict[str, Any] = {
                "startHistoryId": start_history_id,
                "historyTypes": ["messageAdded", "messageDeleted", "labelAdded", "labelRemoved"],
                "maxResults": 100,
            }
            if page_token:
                params["pageToken"] = page_token
            data = await self._get("/gmail/v1/users/me/history", access_token, params=params)
            if data.get("historyId"):
                latest_history_id = str(data["historyId"])

            for record in data.get("history", []):
                if not isinstance(record, dict):
                    continue
                for added in record.get("messagesAdded", []):
                    msg = added.get("message") if isinstance(added, dict) else None
                    if isinstance(msg, dict) and msg.get("id"):
                        msg_id = str(msg["id"])
                        raw_labels = msg.get("labelIds")
                        if isinstance(raw_labels, list) and not is_primary_inbox_labels(raw_labels):
                            remove_ids.add(msg_id)
                            continue
                        remove_ids.discard(msg_id)
                        if msg_id not in seen_upserts:
                            seen_upserts.add(msg_id)
                            upsert_ids.append(msg_id)

                for deleted in record.get("messagesDeleted", []):
                    msg = deleted.get("message") if isinstance(deleted, dict) else None
                    if isinstance(msg, dict) and msg.get("id"):
                        msg_id = str(msg["id"])
                        remove_ids.add(msg_id)
                        if msg_id in seen_upserts:
                            seen_upserts.discard(msg_id)
                            upsert_ids = [mid for mid in upsert_ids if mid != msg_id]

                for lbl_add in record.get("labelsAdded", []):
                    msg = lbl_add.get("message") if isinstance(lbl_add, dict) else None
                    added_lbls = {
                        str(lbl).upper()
                        for lbl in (lbl_add.get("labelIds") or [])
                        if isinstance(lbl_add, dict)
                    }
                    if isinstance(msg, dict) and msg.get("id"):
                        msg_id = str(msg["id"])
                        if any(lbl in EXCLUDED_GMAIL_LABELS for lbl in added_lbls):
                            remove_ids.add(msg_id)
                            if msg_id in seen_upserts:
                                seen_upserts.discard(msg_id)
                                upsert_ids = [mid for mid in upsert_ids if mid != msg_id]

                for lbl_rem in record.get("labelsRemoved", []):
                    msg = lbl_rem.get("message") if isinstance(lbl_rem, dict) else None
                    removed_lbls = {
                        str(lbl).upper()
                        for lbl in (lbl_rem.get("labelIds") or [])
                        if isinstance(lbl_rem, dict)
                    }
                    if isinstance(msg, dict) and msg.get("id"):
                        msg_id = str(msg["id"])
                        if "INBOX" in removed_lbls:
                            remove_ids.add(msg_id)
                            if msg_id in seen_upserts:
                                seen_upserts.discard(msg_id)
                                upsert_ids = [mid for mid in upsert_ids if mid != msg_id]

            page_token = data.get("nextPageToken")
            if not page_token:
                break
        return upsert_ids[:max_results], remove_ids, latest_history_id

    async def list_history_added_ids(
        self,
        access_token: str,
        *,
        start_history_id: str,
        max_results: int = 50,
    ) -> tuple[list[str], str | None]:
        """Backward-compatible wrapper returning newly added message IDs and latest historyId."""
        upsert_ids, _remove_ids, latest = await self.list_history_changes(
            access_token,
            start_history_id=start_history_id,
            max_results=max_results,
        )
        return upsert_ids, latest

    async def get_message(self, access_token: str, message_id: str) -> dict[str, Any]:
        """Fetch full MIME payload for a single Gmail message read-only."""
        return await self._get(
            f"/gmail/v1/users/me/messages/{message_id}",
            access_token,
            params={"format": "full"},
        )
