"""Local-first origin/CSRF validation, loopback checks, and defensive HTTP headers."""

from __future__ import annotations

from urllib.parse import urlparse

from fastapi import Request, Response, status
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware

from app.core.config import Settings
from app.core.errors import ErrorResponse, resolve_request_id

_STATE_CHANGING_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})
_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})


def is_loopback_host(host: str | None) -> bool:
    """Return True only when host resolves to a local loopback address."""
    if not host:
        return False
    normalized = host.strip().lower().strip("[]")
    return normalized in _LOOPBACK_HOSTS


def normalize_origin(raw_origin: str | None) -> str | None:
    """Normalize an Origin or Referer URL down to scheme://netloc."""
    if not raw_origin:
        return None
    cleaned = raw_origin.strip()
    if not cleaned or cleaned.lower() == "null":
        return None
    parsed = urlparse(cleaned)
    if not parsed.scheme or not parsed.netloc:
        return None
    return f"{parsed.scheme.lower()}://{parsed.netloc.lower()}"


class LocalSecurityMiddleware(BaseHTTPMiddleware):
    """Enforce local origin/CSRF checks on state-changing routes and attach security headers."""

    def __init__(self, app, *, settings: Settings) -> None:  # type: ignore[no-untyped-def]
        super().__init__(app)
        self._settings = settings
        self._allowed_origins = {
            norm
            for norm in (
                normalize_origin(settings.frontend_origin),
                f"http://{settings.api_host}:{settings.api_port}".lower(),
            )
            if norm
        }

    async def dispatch(self, request: Request, call_next) -> Response:  # type: ignore[no-untyped-def]
        request_id = getattr(request.state, "request_id", None) or resolve_request_id(request)

        if request.method in _STATE_CHANGING_METHODS:
            sec_fetch_site = request.headers.get("sec-fetch-site", "").strip().lower()
            if sec_fetch_site == "cross-site":
                payload = ErrorResponse(
                    code="cross_site_request_forbidden",
                    message="Cross-site state-changing requests are blocked by ATLAS local policy.",
                    request_id=request_id,
                )
                return JSONResponse(
                    status_code=status.HTTP_403_FORBIDDEN,
                    content=payload.model_dump(mode="json"),
                    headers={"X-Request-ID": request_id},
                )

            origin_hdr = request.headers.get("origin")
            referer_hdr = request.headers.get("referer")
            if origin_hdr is not None:
                norm = normalize_origin(origin_hdr)
                if norm is None or norm not in self._allowed_origins:
                    payload = ErrorResponse(
                        code="origin_forbidden",
                        message="Untrusted request Origin blocked by ATLAS local security policy.",
                        request_id=request_id,
                    )
                    return JSONResponse(
                        status_code=status.HTTP_403_FORBIDDEN,
                        content=payload.model_dump(mode="json"),
                        headers={"X-Request-ID": request_id},
                    )
            elif referer_hdr is not None:
                norm_ref = normalize_origin(referer_hdr)
                if norm_ref is None or norm_ref not in self._allowed_origins:
                    payload = ErrorResponse(
                        code="origin_forbidden",
                        message="Untrusted request Referer blocked by ATLAS local security policy.",
                        request_id=request_id,
                    )
                    return JSONResponse(
                        status_code=status.HTTP_403_FORBIDDEN,
                        content=payload.model_dump(mode="json"),
                        headers={"X-Request-ID": request_id},
                    )

        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        if request.url.path.startswith(self._settings.api_v1_prefix):
            response.headers.setdefault("Cache-Control", "no-store")
        return response
