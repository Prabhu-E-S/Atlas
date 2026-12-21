"""FastAPI dependency providers."""

from fastapi import Request

from app.database.engine import DatabaseManager
from app.documents.document_service import DocumentService
from app.documents.embedding_service import EmbeddingService
from app.documents.retrieval_service import RetrievalService
from app.harness.approval_service import ApprovalService
from app.harness.executor import ToolExecutionService
from app.harness.registry import ToolRegistry
from app.integrations.calendar.sync import GoogleCalendarSyncService
from app.integrations.github.sync import GitHubSyncService
from app.integrations.gmail.sync import GmailSyncService
from app.integrations.google.oauth import GoogleOAuthService
from app.memory.context_service import ContextService
from app.repositories.scheduling import SchedulingRepository
from app.services.action_execution import ActionExecutionService
from app.services.action_extraction import ActionExtractionService
from app.services.action_planner import ActionPlannerService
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


def get_google_oauth_service(request: Request) -> GoogleOAuthService:
    """Return the application-scoped GoogleOAuthService instance."""
    return request.app.state.google_oauth_service  # type: ignore[no-any-return]


def get_action_extraction_service(request: Request) -> ActionExtractionService:
    """Return the application-scoped ActionExtractionService instance."""
    return request.app.state.action_extraction_service  # type: ignore[no-any-return]


def get_gmail_sync_service(request: Request) -> GmailSyncService:
    """Return the application-scoped GmailSyncService instance."""
    return request.app.state.gmail_sync_service  # type: ignore[no-any-return]


def get_google_calendar_sync_service(request: Request) -> GoogleCalendarSyncService:
    """Return the application-scoped GoogleCalendarSyncService instance."""
    return request.app.state.google_calendar_sync_service  # type: ignore[no-any-return]


def get_action_planner_service(request: Request) -> ActionPlannerService:
    """Return the application-scoped ActionPlannerService instance."""
    return request.app.state.action_planner_service  # type: ignore[no-any-return]


def get_action_execution_service(request: Request) -> ActionExecutionService:
    """Return the application-scoped ActionExecutionService instance."""
    return request.app.state.action_execution_service  # type: ignore[no-any-return]


def get_scheduling_repository(request: Request) -> SchedulingRepository:
    """Return the application-scoped SchedulingRepository instance."""
    return request.app.state.scheduling_repository  # type: ignore[no-any-return]
