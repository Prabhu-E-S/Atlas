"""Workflow node container sharing application-scoped ATLAS services cleanly."""

from __future__ import annotations

from dataclasses import dataclass, field

from app.agents import AgentRegistry, build_default_agent_registry
from app.core.config import Settings
from app.database.engine import DatabaseManager
from app.documents.retrieval_service import RetrievalService
from app.harness.executor import ToolExecutionService
from app.harness.registry import ToolRegistry
from app.memory.context_service import ContextService
from app.services.conversation_service import ConversationService
from app.services.model_service import ModelService


@dataclass(slots=True)
class WorkflowDependencies:
    """Trusted domain service dependencies injected into LangGraph nodes."""

    settings: Settings
    db_manager: DatabaseManager
    model_service: ModelService
    conversation_service: ConversationService
    context_service: ContextService
    retrieval_service: RetrievalService
    tool_registry: ToolRegistry
    tool_executor: ToolExecutionService
    agent_registry: AgentRegistry = field(default_factory=build_default_agent_registry)
