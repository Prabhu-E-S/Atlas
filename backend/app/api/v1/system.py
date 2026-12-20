"""System status and capability state endpoints (non-sensitive)."""

from datetime import UTC, datetime
from typing import Literal

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from app.api.deps import (
    get_conversation_service,
    get_db_manager,
    get_embedding_service,
    get_model_service,
    get_tool_registry,
)
from app.core.config import Settings, get_settings
from app.core.errors import resolve_request_id
from app.database.engine import DatabaseManager
from app.database.models.integrations import IntegrationConnection, IntegrationSyncRun
from app.database.models.scheduling import ScheduledJob
from app.documents.embedding_service import EmbeddingService
from app.harness.registry import ToolRegistry
from app.services.conversation_service import ConversationService
from app.services.model_service import ModelService

router = APIRouter(prefix="/system", tags=["system"])


class ServiceReachability(BaseModel):
    """Status summary for a local ATLAS runtime dependency."""

    status: Literal["reachable", "unavailable", "not_configured"]
    detail: str


class CapabilityState(BaseModel):
    """Availability status of an ATLAS capability area."""

    available: bool
    phase: str
    detail: str


class SystemStatusResponse(BaseModel):
    """Safe system overview exposed to the React dashboard shell."""

    status: Literal["ok", "degraded"]
    request_id: str
    app_name: str
    version: str
    environment: str
    phase: str
    server_time: datetime
    services: dict[str, ServiceReachability]
    capabilities: dict[str, CapabilityState]


@router.get("/status", response_model=SystemStatusResponse)
async def get_system_status(
    request: Request,
    settings: Settings = Depends(get_settings),  # noqa: B008
    model_service: ModelService = Depends(get_model_service),  # noqa: B008
    conversation_service: ConversationService = Depends(get_conversation_service),  # noqa: B008
    embedding_service: EmbeddingService = Depends(get_embedding_service),  # noqa: B008
    tool_registry: ToolRegistry = Depends(get_tool_registry),  # noqa: B008
) -> SystemStatusResponse:
    """Return application version, local service reachability, and capability state.

    Never exposes environment variables, filesystem paths, database URLs, or credentials.
    """
    request_id = resolve_request_id(request)
    ollama_health = await model_service.health()
    emb_health = await embedding_service.health()
    db_health = conversation_service.health()

    overall_status: Literal["ok", "degraded"] = (
        "degraded"
        if (
            ollama_health.status == "unavailable"
            or db_health.status == "unavailable"
            or (db_health.status == "reachable" and not db_health.schema_ready)
        )
        else "ok"
    )

    services = {
        "backend_api": ServiceReachability(
            status="reachable",
            detail="Local FastAPI application is serving /api/v1 requests.",
        ),
        "ollama": ServiceReachability(
            status=ollama_health.status,
            detail=ollama_health.detail,
        ),
        "database": ServiceReachability(
            status=db_health.status,
            detail=db_health.detail,
        ),
    }

    capabilities = {
        "system_status": CapabilityState(
            available=True,
            phase="Phase 02",
            detail="Versioned API boundary and system observability active.",
        ),
        "chat": CapabilityState(
            available=ollama_health.status == "reachable",
            phase="Phase 03",
            detail=ollama_health.detail,
        ),
        "conversations": CapabilityState(
            available=(db_health.status == "reachable" and db_health.schema_ready),
            phase="Phase 04",
            detail=db_health.detail,
        ),
        "context_engine": CapabilityState(
            available=(db_health.status == "reachable" and db_health.context_schema_ready),
            phase="Phase 05",
            detail=(
                "Structured projects, tasks, decisions, and provenance ready."
                if (db_health.status == "reachable" and db_health.context_schema_ready)
                else db_health.detail
            ),
        ),
        "documents_rag": CapabilityState(
            available=(db_health.status == "reachable" and db_health.documents_schema_ready),
            phase="Phase 06",
            detail=(
                f"Local documents ready ({emb_health.detail})"
                if (db_health.status == "reachable" and db_health.documents_schema_ready)
                else db_health.detail
            ),
        ),
        "agent_harness": CapabilityState(
            available=(db_health.status == "reachable" and db_health.harness_schema_ready),
            phase="Phase 07",
            detail=(
                (
                    f"{tool_registry.count()} allow-listed read-only tools ready; "
                    "external mutations "
                    + ("enabled." if settings.harness_external_writes_enabled else "disabled.")
                )
                if (db_health.status == "reachable" and db_health.harness_schema_ready)
                else db_health.detail
            ),
        ),
        "workflows": CapabilityState(
            available=(db_health.status == "reachable" and db_health.workflows_schema_ready),
            phase="Phase 08",
            detail=(
                "LangGraph workflow orchestration, checkpointing, and interrupts active."
                if (db_health.status == "reachable" and db_health.workflows_schema_ready)
                else db_health.detail
            ),
        ),
        "specialized_agents": CapabilityState(
            available=(db_health.status == "reachable" and db_health.agents_schema_ready),
            phase="Phase 09",
            detail=(
                "Sequential supervisor and 4 role-scoped agents "
                "(Project, Research, Planning, Communication) ready."
                if (db_health.status == "reachable" and db_health.agents_schema_ready)
                else db_health.detail
            ),
        ),
        "integrations": CapabilityState(
            available=(
                db_health.status == "reachable"
                and db_health.github_schema_ready
                and db_health.google_schema_ready
            ),
            phase="Phase 11",
            detail=(
                "Read-only GitHub PAT, Gmail OAuth PKCE, and Google Calendar integrations ready."
                if (
                    db_health.status == "reachable"
                    and db_health.github_schema_ready
                    and db_health.google_schema_ready
                )
                else db_health.detail
            ),
        ),
        "scheduling": CapabilityState(
            available=db_health.scheduling_schema_ready, phase="Phase 13",
            detail="Durable local scheduling; jobs run only while ATLAS is awake.",
        ),
        "action_execution": CapabilityState(
            available=(db_health.status == "reachable" and db_health.actions_schema_ready),
            phase="Phase 12",
            detail=(
                (
                    "Controlled action plans, payload-hash approvals, local artifacts, "
                    "and external-write locks ready."
                )
                if (db_health.status == "reachable" and db_health.actions_schema_ready)
                else db_health.detail
            ),
        ),
        "security_baseline": CapabilityState(
            available=True,
            phase="Phase 14",
            detail=(
                "Loopback-only binding, local origin/CSRF guard, symlink-safe imports, "
                "and secret-redacted logging active."
            ),
        ),
        "global_search": CapabilityState(
            available=(db_health.status == "reachable" and db_health.context_schema_ready),
            phase="Phase 15",
            detail=(
                "Unified structured-entity + local document retrieval search active."
                if (db_health.status == "reachable" and db_health.context_schema_ready)
                else db_health.detail
            ),
        ),
        "v1_release": CapabilityState(
            available=True,
            phase="Phase 15",
            detail="ATLAS v1 diagnostics, production-like local launcher, and release baseline.",
        ),
    }

    return SystemStatusResponse(
        status=overall_status,
        request_id=request_id,
        app_name=settings.app_name,
        version=settings.app_version,
        environment=settings.app_env,
        phase=settings.app_phase,
        server_time=datetime.now(UTC),
        services=services,
        capabilities=capabilities,
    )


class DiagnosticComponent(BaseModel):
    """Component health, operational detail, and safe remediation step."""

    name: str
    status: Literal["ok", "degraded", "disconnected", "disabled"]
    detail: str
    remediation: str | None = None


class SystemDiagnosticsResponse(BaseModel):
    """Non-secret operational diagnostics for ATLAS v1 Settings & CLI checks."""

    version: str
    phase: str
    overall_status: Literal["ok", "degraded"]
    chat_model: str
    embed_model: str
    model_installed: bool
    scheduler_enabled: bool
    external_writes_enabled: bool
    local_writes_auto_allowed: bool
    destructive_writes_enabled: bool
    import_location: str
    backup_location: str
    tool_count: int
    components: list[DiagnosticComponent] = Field(default_factory=list)


@router.get("/diagnostics", response_model=SystemDiagnosticsResponse)
async def get_system_diagnostics(
    settings: Settings = Depends(get_settings),  # noqa: B008
    model_service: ModelService = Depends(get_model_service),  # noqa: B008
    embedding_service: EmbeddingService = Depends(get_embedding_service),  # noqa: B008
    db_manager: DatabaseManager = Depends(get_db_manager),  # noqa: B008
    tool_registry: ToolRegistry = Depends(get_tool_registry),  # noqa: B008
) -> SystemDiagnosticsResponse:
    """Return non-secret component diagnostics and safe remediation hints."""
    ollama_health = await model_service.health()
    emb_health = await embedding_service.health()
    db_health = db_manager.check_health()

    components: list[DiagnosticComponent] = [
        DiagnosticComponent(
            name="FastAPI Backend",
            status="ok",
            detail=f"Serving {settings.api_v1_prefix} on {settings.api_host}:{settings.api_port}",
        ),
        DiagnosticComponent(
            name="PostgreSQL",
            status="ok"
            if (db_health.status == "reachable" and db_health.schema_ready)
            else "degraded",
            detail=db_health.detail,
            remediation=(
                None
                if (db_health.status == "reachable" and db_health.schema_ready)
                else "Start local PostgreSQL 18 and run 'alembic upgrade head' in backend/."
            ),
        ),
        DiagnosticComponent(
            name="Ollama Runtime",
            status="ok"
            if (ollama_health.status == "reachable" and ollama_health.model_installed)
            else "degraded",
            detail=f"{ollama_health.detail} | Embeddings: {emb_health.detail}",
            remediation=(
                None
                if (ollama_health.status == "reachable" and ollama_health.model_installed)
                else (
                    "Start Ollama on 127.0.0.1:11434 and run "
                    f"'ollama pull {settings.ollama_model}'."
                )
            ),
        ),
    ]

    if db_health.status == "reachable" and (
        db_health.github_schema_ready or db_health.google_schema_ready
    ):
        with db_manager.session_scope() as session:
            conns = {
                c.provider: c
                for c in session.scalars(select(IntegrationConnection)).all()
            }
            for provider_key, label in (("github", "GitHub"), ("google", "Google (Gmail/Cal)")):
                conn = conns.get(provider_key)
                last_sync = session.scalar(
                    select(func.max(IntegrationSyncRun.completed_at)).where(
                        IntegrationSyncRun.provider == provider_key
                    )
                )
                if conn and conn.status == "connected":
                    sync_note = (
                        f"Last sync: {last_sync.isoformat()}"
                        if last_sync
                        else "Connected (no sync run recorded yet)"
                    )
                    components.append(
                        DiagnosticComponent(
                            name=label,
                            status="ok",
                            detail=sync_note,
                        )
                    )
                else:
                    components.append(
                        DiagnosticComponent(
                            name=label,
                            status="disconnected",
                            detail="Not connected (optional read-only integration).",
                            remediation=f"Connect {label} in Settings -> Integrations if needed.",
                        )
                    )

            job_count = (
                int(session.scalar(select(func.count(ScheduledJob.id))) or 0)
                if db_health.scheduling_schema_ready
                else 0
            )
            components.append(
                DiagnosticComponent(
                    name="Local Scheduler",
                    status="ok" if settings.scheduler_enabled else "disabled",
                    detail=(
                        f"Active ({job_count} configured job(s)); runs only while ATLAS is open."
                        if settings.scheduler_enabled
                        else "Disabled via SCHEDULER_ENABLED=false."
                    ),
                )
            )

    overall: Literal["ok", "degraded"] = (
        "degraded"
        if any(c.status == "degraded" for c in components)
        else "ok"
    )
    import_loc = settings.document_import_roots.strip() or f"{settings.data_dir.name}/imports"
    backup_loc = f"{settings.data_dir.name}/backups"
    return SystemDiagnosticsResponse(
        version=settings.app_version,
        phase=settings.app_phase,
        overall_status=overall,
        chat_model=settings.ollama_model,
        embed_model=settings.ollama_embed_model,
        model_installed=ollama_health.model_installed,
        scheduler_enabled=settings.scheduler_enabled,
        external_writes_enabled=settings.harness_external_writes_enabled,
        local_writes_auto_allowed=settings.harness_local_writes_auto_allowed,
        destructive_writes_enabled=settings.harness_destructive_writes_enabled,
        import_location=import_loc,
        backup_location=backup_loc,
        tool_count=tool_registry.count(),
        components=components,
    )
