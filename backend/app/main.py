"""FastAPI application factory, lifespan DB check, health routes, and /api/v1 mounting."""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Literal

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from uvicorn.logging import AccessFormatter

from app.agents import build_default_agent_registry
from app.api.v1.router import api_v1_router
from app.core.config import Settings, get_settings
from app.core.errors import register_exception_handlers, resolve_request_id
from app.core.logging import configure_logging
from app.core.security import LocalSecurityMiddleware, is_loopback_host
from app.database.engine import DatabaseManager
from app.documents.document_service import DocumentService
from app.documents.embedding_service import EmbeddingService
from app.documents.retrieval_service import RetrievalService
from app.harness.approval_service import ApprovalService
from app.harness.executor import ToolExecutionService
from app.harness.registry import ToolRegistry, build_default_tool_registry
from app.integrations.calendar.sync import GoogleCalendarSyncService
from app.integrations.github.sync import GitHubSyncService
from app.integrations.gmail.sync import GmailSyncService
from app.integrations.google.oauth import GoogleOAuthService
from app.memory.context_service import ContextService
from app.repositories.scheduling import SchedulingRepository
from app.scheduler.engine import SchedulerEngine
from app.services.action_execution import ActionExecutionService
from app.services.action_extraction import ActionExtractionService
from app.services.action_planner import ActionPlannerService
from app.services.agent_workflow_service import AgentWorkflowService
from app.services.conversation_service import ConversationService
from app.services.model_service import ModelService
from app.workflows.checkpointer import WorkflowCheckpointerManager
from app.workflows.nodes import WorkflowDependencies

logger = logging.getLogger("atlas.app")


def _configure_access_log_format() -> None:
    """Format Uvicorn access messages after they have been rendered."""
    for handler in logging.getLogger("uvicorn.access").handlers:
        if isinstance(handler.formatter, AccessFormatter):
            handler.setFormatter(logging.Formatter("%(levelname)s:     %(message)s"))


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
    db_manager: DatabaseManager | None = None,
    embedding_service: EmbeddingService | None = None,
    tool_registry: ToolRegistry | None = None,
    checkpointer_manager: WorkflowCheckpointerManager | None = None,
    github_sync_service: GitHubSyncService | None = None,
    google_oauth_service: GoogleOAuthService | None = None,
    gmail_sync_service: GmailSyncService | None = None,
    google_calendar_sync_service: GoogleCalendarSyncService | None = None,
    action_extraction_service: ActionExtractionService | None = None,
) -> FastAPI:
    """Create and configure the FastAPI application instance."""
    cfg = settings or get_settings()
    configure_logging(app_env=cfg.app_env)
    _configure_access_log_format()
    if cfg.app_env != "test" and not is_loopback_host(cfg.api_host):
        raise ValueError(
            f"ATLAS must bind to a loopback host (127.0.0.1/localhost), got '{cfg.api_host}'."
        )

    managed_db = db_manager or DatabaseManager(
        database_url=cfg.database_url,
        allow_sqlite=(cfg.app_env == "test"),
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        db_health = app.state.db_manager.check_health()
        logger.info(
            "Startup database check: status=%s schema_ready=%s",
            db_health.status,
            db_health.schema_ready,
        )
        if db_health.actions_schema_ready:
            recovered = app.state.action_execution_service.recover_interrupted_plans()
            if recovered:
                logger.warning(
                    "Marked %d interrupted action step(s) as outcome_unknown on startup.",
                    recovered,
                )
        app.state.scheduler.start()
        try:
            yield
        finally:
            await app.state.scheduler.stop()
            app.state.agent_workflow_service.dispose()
            app.state.db_manager.dispose()

    application = FastAPI(
        title=cfg.app_name,
        version=cfg.app_version,
        docs_url="/docs" if cfg.app_env != "local" else None,
        redoc_url=None,
        lifespan=lifespan,
    )

    if settings is not None:
        application.dependency_overrides[get_settings] = lambda: cfg

    application.state.model_service = model_service or ModelService.from_settings(cfg)
    application.state.db_manager = managed_db
    application.state.conversation_service = ConversationService(managed_db)
    application.state.context_service = ContextService(managed_db)
    resolved_embedding = embedding_service or EmbeddingService.from_settings(cfg)
    retrieval = RetrievalService(
        db_manager=managed_db,
        embedding_service=resolved_embedding,
    )
    application.state.embedding_service = resolved_embedding
    application.state.retrieval_service = retrieval
    application.state.document_service = DocumentService(
        settings=cfg,
        db_manager=managed_db,
        embedding_service=resolved_embedding,
        retrieval_service=retrieval,
    )
    resolved_registry = tool_registry or build_default_tool_registry(
        managed_db,
        retrieval_service=retrieval,
    )
    resolved_registry.freeze()
    approval_service = ApprovalService(managed_db)
    tool_executor = ToolExecutionService(
        settings=cfg,
        db_manager=managed_db,
        registry=resolved_registry,
        approval_service=approval_service,
    )
    application.state.tool_registry = resolved_registry
    application.state.approval_service = approval_service
    application.state.tool_execution_service = tool_executor
    application.state.github_sync_service = github_sync_service or GitHubSyncService(
        settings=cfg,
        db_manager=managed_db,
    )
    resolved_google_oauth = google_oauth_service or GoogleOAuthService(
        settings=cfg,
        db_manager=managed_db,
    )
    resolved_actions = action_extraction_service or ActionExtractionService(
        db_manager=managed_db,
    )
    application.state.google_oauth_service = resolved_google_oauth
    application.state.action_extraction_service = resolved_actions
    application.state.gmail_sync_service = gmail_sync_service or GmailSyncService(
        settings=cfg,
        db_manager=managed_db,
        oauth_service=resolved_google_oauth,
        action_service=resolved_actions,
    )
    application.state.google_calendar_sync_service = (
        google_calendar_sync_service
        or GoogleCalendarSyncService(
            settings=cfg,
            db_manager=managed_db,
            oauth_service=resolved_google_oauth,
        )
    )
    application.state.action_planner_service = ActionPlannerService(
        settings=cfg,
        db_manager=managed_db,
        registry=resolved_registry,
        approval_service=approval_service,
    )
    application.state.action_execution_service = ActionExecutionService(
        settings=cfg,
        db_manager=managed_db,
        registry=resolved_registry,
        approval_service=approval_service,
        tool_executor=tool_executor,
    )

    workflow_deps = WorkflowDependencies(
        settings=cfg,
        db_manager=managed_db,
        model_service=application.state.model_service,
        conversation_service=application.state.conversation_service,
        context_service=application.state.context_service,
        retrieval_service=retrieval,
        tool_registry=resolved_registry,
        tool_executor=tool_executor,
        agent_registry=build_default_agent_registry(),
    )
    application.state.agent_workflow_service = AgentWorkflowService(
        deps=workflow_deps,
        approval_service=approval_service,
        checkpointer_manager=checkpointer_manager,
    )

    application.state.scheduling_repository = SchedulingRepository(managed_db)
    application.state.scheduler = SchedulerEngine(
        application.state, cfg.scheduler_enabled and cfg.app_env != "test"
    )

    @application.middleware("http")
    async def attach_request_id(request: Request, call_next) -> Response:  # type: ignore[no-untyped-def]
        request_id = resolve_request_id(request)
        request.state.request_id = request_id
        response = await call_next(request)
        response.headers.setdefault("X-Request-ID", request_id)
        return response

    application.add_middleware(LocalSecurityMiddleware, settings=cfg)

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
        db: DatabaseManager = request.app.state.db_manager

        ollama_health = await svc.health()
        db_health = db.check_health()

        is_degraded = (
            ollama_health.status == "unavailable"
            or db_health.status == "unavailable"
            or (db_health.status == "reachable" and not db_health.schema_ready)
        )
        overall = "degraded" if is_degraded else "ready"

        return ReadyHealthResponse(
            status=overall,
            service="atlas-backend",
            version=cfg.app_version,
            dependencies={
                "database": DependencyStatus(
                    status=db_health.status,
                    detail=db_health.detail,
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
