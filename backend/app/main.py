"""FastAPI application factory, health routes, and versioned /api/v1 mounting."""

from typing import Literal

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from app.api.v1.router import api_v1_router
from app.core.config import Settings, get_settings
from app.core.errors import register_exception_handlers, resolve_request_id
from app.services.model_service import ModelService


class LiveHealthResponse(BaseModel):
    """Process liveness response without internal configuration leakage."""

    status: Literal["ok"] = "ok"
    service: str
    version: str


class DependencyStatus(BaseModel):
    """Non-sensitive status summary for an optional or deferred dependency."""

    status: str
    detail: str


class ReadyHealthResponse(BaseModel):
    """Readiness response reporting optional downstream services safely."""

    status: str
    service: str
    version: str
    dependencies: dict[str, DependencyStatus]


def create_app(
    settings: Settings | None = None,
    model_service: ModelService | None = None,
) -> FastAPI:
    """Create and configure the FastAPI application instance."""
    cfg = settings or get_settings()

    application = FastAPI(
        title=cfg.app_name,
        version=cfg.app_version,
        docs_url="/docs" if cfg.app_env != "local" else None,
        redoc_url=None,
    )

    if settings is not None:
        application.dependency_overrides[get_settings] = lambda: cfg

    application.state.model_service = model_service or ModelService.from_settings(cfg)

    @application.middleware("http")
    async def attach_request_id(request: Request, call_next) -> Response:  # type: ignore[no-untyped-def]
        request_id = resolve_request_id(request)
        request.state.request_id = request_id
        response = await call_next(request)
        response.headers.setdefault("X-Request-ID", request_id)
        return response

    application.add_middleware(
        CORSMiddleware,
        allow_origins=[cfg.frontend_origin],
        allow_credentials=False,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Content-Type", "X-Request-ID"],
    )

    register_exception_handlers(application)

    @application.get("/health/live", response_model=LiveHealthResponse, tags=["health"])
    def health_live() -> LiveHealthResponse:
        """Verify that the FastAPI process is alive."""
        return LiveHealthResponse(
            status="ok",
            service="atlas-backend",
            version=cfg.app_version,
        )

    @application.get("/health/ready", response_model=ReadyHealthResponse, tags=["health"])
    async def health_ready(request: Request) -> ReadyHealthResponse:
        """Report service readiness without crashing when optional services fail."""
        svc: ModelService = request.app.state.model_service
        ollama_health = await svc.health()
        overall = "degraded" if ollama_health.status == "unavailable" else "ready"

        return ReadyHealthResponse(
            status=overall,
            service="atlas-backend",
            version=cfg.app_version,
            dependencies={
                "database": DependencyStatus(
                    status="not_configured",
                    detail="Database integration is scheduled for Phase 04.",
                ),
                "ollama": DependencyStatus(
                    status=ollama_health.status,
                    detail=ollama_health.detail,
                ),
            },
        )

    application.include_router(api_v1_router, prefix=cfg.api_v1_prefix)

    return application


app = create_app()
