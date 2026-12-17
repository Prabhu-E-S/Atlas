"""FastAPI dependency providers."""

from fastapi import Request

from app.database.engine import DatabaseManager
from app.documents.document_service import DocumentService
from app.documents.embedding_service import EmbeddingService
from app.documents.retrieval_service import RetrievalService
from app.harness.approval_service import ApprovalService
from app.harness.executor import ToolExecutionService
from app.harness.registry import ToolRegistry
from app.integrations.github.sync import GitHubSyncService
from app.memory.context_service import ContextService
from app.services.agent_workflow_service import AgentWorkflowService
from app.services.conversation_service import ConversationService
from app.services.model_service import ModelService


def get_model_service(request: Request) -> ModelService:
    """Return the application-scoped ModelService instance."""
    return request.app.state.model_service  # type: ignore[no-any-return]


def get_db_manager(request: Request) -> DatabaseManager:
    """Return the application-scoped DatabaseManager instance."""
    return request.app.state.db_manager  # type: ignore[no-any-return]


def get_conversation_service(request: Request) -> ConversationService:
    """Return the application-scoped ConversationService instance."""
    return request.app.state.conversation_service  # type: ignore[no-any-return]


def get_context_service(request: Request) -> ContextService:
    """Return the application-scoped ContextService instance."""
    return request.app.state.context_service  # type: ignore[no-any-return]


def get_embedding_service(request: Request) -> EmbeddingService:
    """Return the application-scoped EmbeddingService instance."""
    return request.app.state.embedding_service  # type: ignore[no-any-return]


def get_retrieval_service(request: Request) -> RetrievalService:
    """Return the application-scoped RetrievalService instance."""
    return request.app.state.retrieval_service  # type: ignore[no-any-return]


def get_document_service(request: Request) -> DocumentService:
    """Return the application-scoped DocumentService instance."""
    return request.app.state.document_service  # type: ignore[no-any-return]


def get_tool_registry(request: Request) -> ToolRegistry:
    """Return the startup-frozen ToolRegistry instance."""
    return request.app.state.tool_registry  # type: ignore[no-any-return]


def get_approval_service(request: Request) -> ApprovalService:
    """Return the application-scoped ApprovalService instance."""
    return request.app.state.approval_service  # type: ignore[no-any-return]


def get_tool_execution_service(request: Request) -> ToolExecutionService:
    """Return the application-scoped ToolExecutionService instance."""
    return request.app.state.tool_execution_service  # type: ignore[no-any-return]


def get_agent_workflow_service(request: Request) -> AgentWorkflowService:
    """Return the application-scoped AgentWorkflowService instance."""
    return request.app.state.agent_workflow_service  # type: ignore[no-any-return]


def get_github_sync_service(request: Request) -> GitHubSyncService:
    """Return the application-scoped GitHubSyncService instance."""
    return request.app.state.github_sync_service  # type: ignore[no-any-return]
