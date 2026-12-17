"""FastAPI dependency providers."""

from fastapi import Request

from app.database.engine import DatabaseManager
from app.memory.context_service import ContextService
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
