"""List, create, and read endpoints for persistent conversations."""

from fastapi import APIRouter, Depends, Query, status

from app.api.deps import get_conversation_service
from app.schemas.conversations import (
    ConversationDetailResponse,
    ConversationListResponse,
    ConversationSummary,
    CreateConversationRequest,
    DeleteConversationResponse,
)
from app.services.conversation_service import ConversationService

router = APIRouter(prefix="/conversations", tags=["conversations"])


@router.get("", response_model=ConversationListResponse)
def list_conversations(
    limit: int = Query(default=20, ge=1, le=50),
    offset: int = Query(default=0, ge=0),
    conversation_service: ConversationService = Depends(get_conversation_service),  # noqa: B008
) -> ConversationListResponse:
    """Return paginated list of saved conversations ordered by latest activity."""
    return conversation_service.list_conversations(limit=limit, offset=offset)


@router.post("", response_model=ConversationSummary, status_code=status.HTTP_201_CREATED)
def create_conversation(
    payload: CreateConversationRequest | None = None,
    conversation_service: ConversationService = Depends(get_conversation_service),  # noqa: B008
) -> ConversationSummary:
    """Create a new persisted conversation thread."""
    title = payload.title if payload else None
    return conversation_service.create_conversation(title=title)


@router.get("/{conversation_id}", response_model=ConversationDetailResponse)
def get_conversation(
    conversation_id: str,
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    conversation_service: ConversationService = Depends(get_conversation_service),  # noqa: B008
) -> ConversationDetailResponse:
    """Return a conversation and its paginated message history."""
    return conversation_service.get_conversation_detail(
        conversation_id=conversation_id,
        limit=limit,
        offset=offset,
    )


@router.delete("/{conversation_id}", response_model=DeleteConversationResponse)
def delete_conversation(
    conversation_id: str,
    conversation_service: ConversationService = Depends(get_conversation_service),  # noqa: B008
) -> DeleteConversationResponse:
    """Delete a saved conversation and its persisted message history."""
    return conversation_service.delete_conversation(conversation_id=conversation_id)
