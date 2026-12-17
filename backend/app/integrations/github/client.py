"""Authenticated read-only GitHub HTTP client with pagination and rate-limit handling."""

from __future__ import annotations

import asyncio
import re
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlparse

import httpx

from app.core.errors import AtlasAPIError

_LINK_NEXT_RE = re.compile(r'<([^>]+)>;\s*rel="next"')
_ALLOWED_LOCAL_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})


class GitHubClientError(AtlasAPIError):
    """Normalized GitHub REST API error safe for HTTP responses and sync logs."""


class GitHubRateLimitError(GitHubClientError):
    """Explicit rate-limit error carrying reset timestamp when retry cap is exceeded."""

    def __init__(
        self,
        message: str,
        *,
        retry_after_seconds: float | None = None,
        reset_at: datetime | None = None,
    ) -> None:
        super().__init__(
            code="github_rate_limited",
            message=message,
            status_code=429,
        )
        self.retry_after_seconds = retry_after_seconds
        self.reset_at = reset_at


def validate_github_base_url(base_url: str) -> str:
    """Restrict GitHub API base URL to official api.github.com or local test server."""
    cleaned = base_url.strip().rstrip("/")
    parsed = urlparse(cleaned)
    host = (parsed.hostname or "").lower()
    if parsed.scheme == "https" and host == "api.github.com":
        return cleaned
    if parsed.scheme in {"http", "https"} and host in _ALLOWED_LOCAL_HOSTS:
        return cleaned
    raise GitHubClientError(
        code="invalid_github_base_url",
        message="GitHub API base URL must point to https://api.github.com or loopback test host.",
        status_code=400,
    )


def _parse_iso_dt(value: str | None) -> datetime | None:
    if not value:
        return None
    normalized = value.replace("Z", "+00:00")
    try:
        dt = datetime.fromisoformat(normalized)
        return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)
    except ValueError:
        return None


def _compute_rate_limit_wait(headers: httpx.Headers) -> tuple[float, datetime | None]:
    retry_after = headers.get("Retry-After")
    reset_raw = headers.get("X-RateLimit-Reset")
    reset_dt: datetime | None = None

    if reset_raw:
        try:
            reset_ts = int(reset_raw)
            reset_dt = datetime.fromtimestamp(reset_ts, tz=UTC)
        except ValueError:
            reset_dt = None

    if retry_after:
        try:
            return max(0.1, float(retry_after)), reset_dt
        except ValueError:
            pass

    if reset_dt is not None:
        delta = (reset_dt - datetime.now(UTC)).total_seconds()
        if delta > 0:
            return delta, reset_dt

    return 1.0, reset_dt


class GitHubClient:
    """Read-only GitHub REST API v3 client strictly using GET requests."""

    def __init__(
        self,
        *,
        token: str,
        base_url: str = "https://api.github.com",
        api_version: str = "2022-11-28",
        timeout_seconds: float = 15.0,
        max_retry_wait_seconds: float = 2.0,
        max_retries: int = 2,
        transport: httpx.AsyncBaseTransport | None = None,
        sleep_fn: Callable[[float], Awaitable[None]] | None = None,
    ) -> None:
        if not token or not token.strip():
            raise GitHubClientError(
                code="github_token_missing",
                message="GitHub fine-grained PAT is not configured.",
                status_code=400,
            )
        self._token = token.strip()
        self._base_url = validate_github_base_url(base_url)
        self._parsed_base = urlparse(self._base_url)
        self._api_version = api_version
        self._timeout_seconds = timeout_seconds
        self._max_retry_wait = max_retry_wait_seconds
        self._max_retries = max_retries
        self._transport = transport
        self._sleep_fn = sleep_fn or asyncio.sleep

    def _headers(self) -> dict[str, str]:
        return {
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {self._token}",
            "X-GitHub-Api-Version": self._api_version,
            "User-Agent": "ATLAS-Local-Workspace/0.1.0",
        }

    def _build_client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            base_url=self._base_url,
            timeout=httpx.Timeout(connect=5.0, read=self._timeout_seconds, write=10.0, pool=5.0),
            headers=self._headers(),
            transport=self._transport,
        )

    def _validate_next_url(self, next_url: str) -> str:
        parsed = urlparse(next_url)
        if parsed.scheme != self._parsed_base.scheme or parsed.netloc != self._parsed_base.netloc:
            raise GitHubClientError(
                code="unsafe_github_pagination_url",
                message="Refused unexpected cross-origin GitHub pagination URL.",
                status_code=502,
            )
        return next_url

    async def _request_json(
        self,
        path_or_url: str,
        *,
        params: dict[str, Any] | None = None,
    ) -> tuple[Any, httpx.Headers]:
        """Execute one read-only GET call with rate-limit backoff and error normalization."""
        async with self._build_client() as client:
            attempt = 0
            while True:
                try:
                    response = await client.get(path_or_url, params=params)
                except httpx.TimeoutException as exc:
                    raise GitHubClientError(
                        code="github_timeout",
                        message="Timed out waiting for GitHub API response.",
                        status_code=504,
                    ) from exc
                except httpx.RequestError as exc:
                    raise GitHubClientError(
                        code="github_unreachable",
                        message="Unable to reach GitHub API endpoint cleanly.",
                        status_code=503,
                    ) from exc

                status = response.status_code
                if status == 200:
                    return response.json(), response.headers

                if status == 401:
                    raise GitHubClientError(
                        code="github_unauthorized",
                        message=(
                            "GitHub token was rejected (401 Unauthorized). "
                            "Check PAT expiration/scopes."
                        ),
                        status_code=401,
                    )

                if status == 404:
                    raise GitHubClientError(
                        code="github_not_found",
                        message=(
                            "Requested GitHub resource or repository was not found "
                            "(or not permitted by PAT)."
                        ),
                        status_code=404,
                    )

                is_rate_limit = status == 429 or (
                    status == 403
                    and (
                        response.headers.get("X-RateLimit-Remaining") == "0"
                        or "rate limit" in response.text.lower()
                    )
                )
                if is_rate_limit:
                    wait_s, reset_at = _compute_rate_limit_wait(response.headers)
                    if attempt < self._max_retries and wait_s <= self._max_retry_wait:
                        attempt += 1
                        await self._sleep_fn(wait_s)
                        continue
                    reset_txt = reset_at.isoformat() if reset_at else "soon"
                    raise GitHubRateLimitError(
                        f"GitHub API rate limit exceeded; retry after {wait_s:.1f}s "
                        f"(reset: {reset_txt}).",
                        retry_after_seconds=wait_s,
                        reset_at=reset_at,
                    )

                if status == 403:
                    raise GitHubClientError(
                        code="github_forbidden",
                        message=(
                            "GitHub token lacks read permission for this resource "
                            "(grant metadata/contents/issues/pull-requests read access)."
                        ),
                        status_code=403,
                    )

                raise GitHubClientError(
                    code="github_api_error",
                    message=f"GitHub API returned unexpected HTTP {status}.",
                    status_code=502,
                )

    async def _paginate(
        self,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        max_items: int = 50,
        stop_before_dt: datetime | None = None,
    ) -> list[dict[str, Any]]:
        collected: list[dict[str, Any]] = []
        next_target: str | None = path
        next_params: dict[str, Any] | None = dict(params) if params else None

        while next_target and len(collected) < max_items:
            payload, headers = await self._request_json(next_target, params=next_params)
            if not isinstance(payload, list):
                break
            if not payload:
                break

            reached_cursor = False
            for item in payload:
                if not isinstance(item, dict):
                    continue
                if stop_before_dt is not None:
                    updated_dt = _parse_iso_dt(item.get("updated_at"))
                    if updated_dt is not None and updated_dt < stop_before_dt:
                        reached_cursor = True
                        break
                collected.append(item)
                if len(collected) >= max_items:
                    break

            if reached_cursor or len(collected) >= max_items:
                break

            link_header = headers.get("Link", "")
            match = _LINK_NEXT_RE.search(link_header)
            if not match:
                break
            next_target = self._validate_next_url(match.group(1))
            next_params = None

        return collected

    async def get_viewer(self) -> dict[str, Any]:
        """Verify fine-grained PAT read access via GET /user."""
        data, _ = await self._request_json("/user")
        if not isinstance(data, dict):
            raise GitHubClientError(
                code="invalid_github_response",
                message="Unexpected response from GitHub /user endpoint.",
                status_code=502,
            )
        return data

    async def list_accessible_repos(self, *, max_items: int = 60) -> list[dict[str, Any]]:
        """List repositories visible to the configured read-only PAT (for explicit selection)."""
        return await self._paginate(
            "/user/repos",
            params={"per_page": 30, "sort": "updated", "direction": "desc"},
            max_items=max_items,
        )

    async def get_repository(self, full_name: str) -> dict[str, Any]:
        """Fetch repository metadata for one allow-listed owner/repo."""
        data, _ = await self._request_json(f"/repos/{full_name}")
        if not isinstance(data, dict):
            raise GitHubClientError(
                code="invalid_github_response",
                message=f"Unexpected repository response for '{full_name}'.",
                status_code=502,
            )
        return data

    async def list_issues(
        self,
        full_name: str,
        *,
        since: datetime | None = None,
        max_items: int = 50,
    ) -> list[dict[str, Any]]:
        """List pure issues (filtering out pull_request entries returned by /issues)."""
        params: dict[str, Any] = {
            "state": "all",
            "sort": "updated",
            "direction": "desc",
            "per_page": min(30, max_items),
        }
        if since is not None:
            params["since"] = since.astimezone(UTC).isoformat().replace("+00:00", "Z")
        items = await self._paginate(
            f"/repos/{full_name}/issues",
            params=params,
            max_items=max_items * 2,
        )
        return [it for it in items if "pull_request" not in it][:max_items]

    async def list_pull_requests(
        self,
        full_name: str,
        *,
        since: datetime | None = None,
        max_items: int = 50,
    ) -> list[dict[str, Any]]:
        """List pull requests bounded by updated_at cursor."""
        return await self._paginate(
            f"/repos/{full_name}/pulls",
            params={
                "state": "all",
                "sort": "updated",
                "direction": "desc",
                "per_page": min(30, max_items),
            },
            max_items=max_items,
            stop_before_dt=since,
        )

    async def list_commits(
        self,
        full_name: str,
        *,
        since: datetime | None = None,
        max_items: int = 30,
    ) -> list[dict[str, Any]]:
        """List recent repository commits since optional cursor timestamp."""
        params: dict[str, Any] = {"per_page": min(30, max_items)}
        if since is not None:
            params["since"] = since.astimezone(UTC).isoformat().replace("+00:00", "Z")
        return await self._paginate(
            f"/repos/{full_name}/commits",
            params=params,
            max_items=max_items,
        )
