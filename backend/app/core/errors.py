"""Consistent API exception types, request ID correlation, and safe error serialization."""

from __future__ import annotations

import logging
import re
from uuid import uuid4

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from starlette.exceptions import HTTPException as StarletteHTTPException

logger = logging.getLogger("atlas.errors")

_SAFE_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9_-]{8,64}$")


class FieldError(BaseModel):
    """Structured validation error for an individual request field."""

    field: str
    message: str


class ErrorResponse(BaseModel):
    """Standardized Phase 02 API error envelope without stack trace exposure."""

    code: str
    message: str
    request_id: str
    field_errors: list[FieldError] | None = Field(default=None)


class AtlasAPIError(Exception):
    """Base exception for domain and API errors serialized into ErrorResponse."""

    def __init__(
        self,
        *,
        code: str,
        message: str,
        status_code: int = status.HTTP_400_BAD_REQUEST,
        field_errors: list[FieldError] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code
        self.field_errors = field_errors


class ServiceUnavailableError(AtlasAPIError):
    """Raised when a required local dependency is unavailable."""

    def __init__(self, message: str = "Required local service is unavailable.") -> None:
        super().__init__(
            code="service_unavailable",
            message=message,
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        )


class ModelUnavailableError(AtlasAPIError):
    """Raised when the local model runtime or configured model is unavailable."""

    def __init__(
        self,
        message: str = "Local model service is unavailable.",
        *,
        code: str = "model_unavailable",
    ) -> None:
        super().__init__(
            code=code,
            message=message,
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        )


class ModelBusyError(AtlasAPIError):
    """Raised when the single-concurrency local generation slot is already in use."""

    def __init__(
        self,
        message: str = (
            "Local model is busy with another request. "
            "Please wait or stop the active generation."
        ),
    ) -> None:
        super().__init__(
            code="model_busy",
            message=message,
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
        )


class ModelTimeoutError(AtlasAPIError):
    """Raised when local model inference exceeds the configured timeout."""

    def __init__(self, message: str = "Local model inference timed out.") -> None:
        super().__init__(
            code="model_timeout",
            message=message,
            status_code=status.HTTP_504_GATEWAY_TIMEOUT,
        )


class DatabaseUnavailableError(AtlasAPIError):
    """Raised when PostgreSQL is unconfigured, offline, or missing migrations."""

    def __init__(
        self,
        message: str = "Local PostgreSQL database is unavailable.",
        *,
        code: str = "database_unavailable",
    ) -> None:
        super().__init__(
            code=code,
            message=message,
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        )


class ConversationNotFoundError(AtlasAPIError):
    """Raised when a requested conversation ID does not exist."""

    def __init__(self, conversation_id: str) -> None:
        super().__init__(
            code="conversation_not_found",
            message=f"Conversation '{conversation_id}' was not found.",
            status_code=status.HTTP_404_NOT_FOUND,
        )


def resolve_request_id(request: Request) -> str:
    """Get or generate a safe correlation request ID for the current request."""
    existing = getattr(request.state, "request_id", None)
    if isinstance(existing, str) and existing:
        return existing

    candidate = request.headers.get("X-Request-ID", "").strip()
    if _SAFE_REQUEST_ID_RE.match(candidate):
        return candidate
    return str(uuid4())


def _error_json_response(
    *,
    status_code: int,
    code: str,
    message: str,
    request_id: str,
    field_errors: list[FieldError] | None = None,
) -> JSONResponse:
    payload = ErrorResponse(
        code=code,
        message=message,
        request_id=request_id,
        field_errors=field_errors,
    )
    return JSONResponse(
        status_code=status_code,
        content=payload.model_dump(exclude_none=True),
        headers={"X-Request-ID": request_id},
    )


def register_exception_handlers(app: FastAPI) -> None:
    """Register global exception handlers enforcing the consistent error envelope."""

    @app.exception_handler(AtlasAPIError)
    async def handle_atlas_error(request: Request, exc: AtlasAPIError) -> JSONResponse:
        request_id = resolve_request_id(request)
        return _error_json_response(
            status_code=exc.status_code,
            code=exc.code,
            message=exc.message,
            request_id=request_id,
            field_errors=exc.field_errors,
        )

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        request_id = resolve_request_id(request)
        fields = [
            FieldError(
                field=".".join(str(part) for part in err.get("loc", ())),
                message=str(err.get("msg", "Invalid value")),
            )
            for err in exc.errors()
        ]
        return _error_json_response(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            code="validation_error",
            message="Request validation failed.",
            request_id=request_id,
            field_errors=fields or None,
        )

    @app.exception_handler(StarletteHTTPException)
    async def handle_http_exception(
        request: Request, exc: StarletteHTTPException
    ) -> JSONResponse:
        request_id = resolve_request_id(request)
        code = "not_found" if exc.status_code == status.HTTP_404_NOT_FOUND else "http_error"
        message = exc.detail if isinstance(exc.detail, str) else "Request failed."
        return _error_json_response(
            status_code=exc.status_code,
            code=code,
            message=message,
            request_id=request_id,
        )

    @app.exception_handler(Exception)
    async def handle_unexpected_error(request: Request, exc: Exception) -> JSONResponse:
        request_id = resolve_request_id(request)
        logger.exception("Unhandled error for request_id=%s: %s", request_id, type(exc).__name__)
        return _error_json_response(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            code="internal_error",
            message="An unexpected internal error occurred.",
            request_id=request_id,
        )
