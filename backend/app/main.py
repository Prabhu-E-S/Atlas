"""FastAPI application factory and Phase 01 health routes."""

from typing import Literal

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from app.core.config import Settings, get_settings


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


def create_app(settings: Settings | None = None) -> FastAPI:
    """Create and configure the FastAPI application instance."""
    cfg = settings or get_settings()

    application = FastAPI(
        title=cfg.app_name,
        version=cfg.app_version,
        docs_url="/docs" if cfg.app_env != "local" else None,
        redoc_url=None,
    )

    application.add_middleware(
        CORSMiddleware,
        allow_origins=[cfg.frontend_origin],
        allow_credentials=False,
        allow_methods=["GET", "OPTIONS"],
        allow_headers=["Content-Type"],
    )

    @application.get("/health/live", response_model=LiveHealthResponse, tags=["health"])
    def health_live() -> LiveHealthResponse:
        """Verify that the FastAPI process is alive."""
        return LiveHealthResponse(
            status="ok",
            service="atlas-backend",
            version=cfg.app_version,
        )

    @application.get("/health/ready", response_model=ReadyHealthResponse, tags=["health"])
    def health_ready() -> ReadyHealthResponse:
        """Report service readiness without crashing when optional services are deferred."""
        db_status = DependencyStatus(
            status="not_configured",
            detail="Database integration is scheduled for Phase 04.",
        )
        ollama_status = DependencyStatus(
            status="not_configured",
            detail="Local model inference is scheduled for Phase 03.",
        )
        return ReadyHealthResponse(
            status="ready",
            service="atlas-backend",
            version=cfg.app_version,
            dependencies={
                "database": db_status,
                "ollama": ollama_status,
            },
        )

    return application


app = create_app()
