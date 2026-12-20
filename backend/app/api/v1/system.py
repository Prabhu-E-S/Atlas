"""System status and capability state endpoints (non-sensitive)."""

from datetime import UTC, datetime
from typing import Literal

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel

from app.api.deps import (
    get_conversation_service,
    get_embedding_service,
    get_model_service,
    get_tool_registry,
)
from app.core.config import Settings, get_settings
from app.core.errors import resolve_request_id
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
