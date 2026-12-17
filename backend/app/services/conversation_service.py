"""Application service managing persistent conversations and chat history."""

from __future__ import annotations

from typing import Any, Literal
from uuid import UUID

from sqlalchemy.exc import SQLAlchemyError

from app.core.errors import (
    AtlasAPIError,
    ConversationNotFoundError,
    DatabaseUnavailableError,
)
from app.database.engine import DatabaseManager
from app.database.models.conversations import Conversation, Message
from app.repositories.conversations import ConversationRepository
from app.schemas.chat import ChatHistoryMessage
from app.schemas.conversations import (
    ConversationDetailResponse,
    ConversationListResponse,
    ConversationSummary,
    DatabaseHealthStatus,
    DeleteConversationResponse,
    MessageRecord,
)


def _derive_title(content: str) -> str:
    cleaned = " ".join(content.strip().split())
    if not cleaned:
        return "New conversation"
    if len(cleaned) <= 72:
        return cleaned
    return f"{cleaned[:69].rstrip()}..."


def _to_summary(conversation: Conversation, message_count: int) -> ConversationSummary:
    return ConversationSummary(
        id=conversation.id,
        title=conversation.title,
        created_at=conversation.created_at,
        updated_at=conversation.updated_at,
        message_count=message_count,
    )


def _to_message_record(message: Message) -> MessageRecord:
    role: Literal["user", "assistant"] = (
        "user" if message.role == "user" else "assistant"
    )
    status_val: Literal["completed", "incomplete", "error"]
    if message.status == "incomplete":
        status_val = "incomplete"
    elif message.status == "error":
        status_val = "error"
    else:
        status_val = "completed"

    return MessageRecord(
        id=message.id,
        conversation_id=message.conversation_id,
        role=role,
        content=message.content,
        status=status_val,
        created_at=message.created_at,
        metadata=message.metadata_json,
    )


def _parse_uuid(raw_id: str) -> UUID:
    try:
        return UUID(raw_id)
    except ValueError as exc:
        raise AtlasAPIError(
            code="invalid_conversation_id",
            message="Conversation ID must be a valid UUID.",
            status_code=422,
        ) from exc


class ConversationService:
    """Orchestrates conversation persistence via DatabaseManager and Repository."""

    def __init__(self, db_manager: DatabaseManager) -> None:
        self._db = db_manager

    def health(self) -> DatabaseHealthStatus:
        """Return non-sensitive database health and schema readiness."""
        return self._db.check_health()

    def _ensure_ready(self) -> None:
        health = self._db.check_health()
        if health.status != "reachable" or not health.schema_ready:
            raise DatabaseUnavailableError(health.detail)

    def create_conversation(self, *, title: str | None = None) -> ConversationSummary:
        self._ensure_ready()
        safe_title = _derive_title(title or "New conversation")
        try:
            with self._db.session_scope() as session:
                repo = ConversationRepository(session)
                convo = repo.create_conversation(title=safe_title)
                return _to_summary(convo, 0)
        except SQLAlchemyError as exc:
            raise DatabaseUnavailableError(
                "Failed to persist conversation to PostgreSQL."
            ) from exc

    def list_conversations(
        self, *, limit: int = 20, offset: int = 0
    ) -> ConversationListResponse:
        self._ensure_ready()
        try:
            with self._db.session_scope() as session:
                repo = ConversationRepository(session)
                rows, total = repo.list_conversations(limit=limit, offset=offset)
                items = [_to_summary(convo, count) for convo, count in rows]
                return ConversationListResponse(
                    items=items,
                    total=total,
                    limit=limit,
                    offset=offset,
                    has_more=(offset + len(items)) < total,
                )
        except SQLAlchemyError as exc:
            raise DatabaseUnavailableError(
                "Failed to load conversations from PostgreSQL."
            ) from exc

    def get_conversation_detail(
        self,
        *,
        conversation_id: str,
        limit: int = 50,
        offset: int = 0,
    ) -> ConversationDetailResponse:
        self._ensure_ready()
        parsed_id = _parse_uuid(conversation_id)
        try:
            with self._db.session_scope() as session:
                repo = ConversationRepository(session)
                convo = repo.get_conversation(parsed_id)
                if convo is None:
                    raise ConversationNotFoundError(conversation_id)
                msgs, total = repo.list_messages(
                    conversation_id=parsed_id,
                    limit=limit,
                    offset=offset,
                )
                return ConversationDetailResponse(
                    conversation=_to_summary(convo, total),
                    messages=[_to_message_record(m) for m in msgs],
                    total_messages=total,
                    limit=limit,
                    offset=offset,
                    has_more=(offset + len(msgs)) < total,
                )
        except ConversationNotFoundError:
            raise
        except SQLAlchemyError as exc:
            raise DatabaseUnavailableError(
                "Failed to read conversation messages from PostgreSQL."
            ) from exc

    def prepare_chat_turn(
        self,
        *,
        conversation_id: str | None,
        user_content: str,
        history_limit: int = 16,
    ) -> tuple[str, list[ChatHistoryMessage]]:
        """Load or create a conversation, fetch prior completed history, and save user turn."""
        self._ensure_ready()
        parsed_id = _parse_uuid(conversation_id) if conversation_id else None

        try:
            with self._db.session_scope() as session:
                repo = ConversationRepository(session)
                if parsed_id is not None:
                    convo = repo.get_conversation(parsed_id)
                    if convo is None:
                        raise ConversationNotFoundError(str(parsed_id))
                    prior = repo.get_recent_completed_messages(
                        conversation_id=convo.id,
                        limit=history_limit,
                    )
                    history = [
                        ChatHistoryMessage(
                            role=("user" if m.role == "user" else "assistant"),
                            content=m.content,
                        )
                        for m in prior
                    ]
                else:
                    convo = repo.create_conversation(title=_derive_title(user_content))
                    history = []

                repo.add_message(
                    conversation=convo,
                    role="user",
                    content=user_content,
                    status="completed",
                )
                return str(convo.id), history
        except ConversationNotFoundError:
            raise
        except SQLAlchemyError as exc:
            raise DatabaseUnavailableError(
                "Failed to persist incoming user message to PostgreSQL."
            ) from exc

    def record_assistant_turn(
        self,
        *,
        conversation_id: str,
        content: str,
        status: Literal["completed", "incomplete", "error"],
        metadata: dict[str, Any] | None = None,
    ) -> MessageRecord | None:
        """Persist assistant output after streaming finishes, fails, or is cancelled.

        Never stores an empty or interrupted generation as 'completed'.
        """
        if not content.strip() and status != "completed":
            return None

        parsed_id = _parse_uuid(conversation_id)
        try:
            with self._db.session_scope() as session:
                repo = ConversationRepository(session)
                convo = repo.get_conversation(parsed_id)
                if convo is None:
                    return None
                msg = repo.add_message(
                    conversation=convo,
                    role="assistant",
                    content=content,
                    status=status,
                    metadata=metadata,
                )
                return _to_message_record(msg)
        except SQLAlchemyError:
            # Never crash mid-cleanup on disconnect if DB drops after streaming started.
            return None

    def delete_conversation(self, *, conversation_id: str) -> DeleteConversationResponse:
        """Delete a saved conversation and cascade-delete all persisted messages."""
        self._ensure_ready()
        parsed_id = _parse_uuid(conversation_id)
        try:
            with self._db.session_scope() as session:
                repo = ConversationRepository(session)
                deleted = repo.delete_conversation(parsed_id)
                if not deleted:
                    raise ConversationNotFoundError(conversation_id)
                return DeleteConversationResponse(
                    deleted=True,
                    conversation_id=parsed_id,
                )
        except ConversationNotFoundError:
            raise
        except SQLAlchemyError as exc:
            raise DatabaseUnavailableError(
                "Failed to delete conversation from PostgreSQL."
            ) from exc
