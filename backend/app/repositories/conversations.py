"""Repository layer for PostgreSQL conversation and message queries."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.database.models.conversations import Conversation, Message


class ConversationRepository:
    """Encapsulates ORM queries for conversations and messages."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def create_conversation(self, *, title: str) -> Conversation:
        now = datetime.now(UTC)
        conversation = Conversation(title=title, created_at=now, updated_at=now)
        self._session.add(conversation)
        self._session.flush()
        return conversation

    def get_conversation(self, conversation_id: UUID) -> Conversation | None:
        return self._session.get(Conversation, conversation_id)

    def count_messages(self, conversation_id: UUID) -> int:
        stmt = select(func.count(Message.id)).where(
            Message.conversation_id == conversation_id
        )
        return int(self._session.scalar(stmt) or 0)

    def list_conversations(
        self, *, limit: int, offset: int
    ) -> tuple[list[tuple[Conversation, int]], int]:
        total_stmt = select(func.count(Conversation.id))
        total = int(self._session.scalar(total_stmt) or 0)

        msg_count_sub = (
            select(
                Message.conversation_id,
                func.count(Message.id).label("msg_count"),
            )
            .group_by(Message.conversation_id)
            .subquery()
        )

        stmt = (
            select(
                Conversation,
                func.coalesce(msg_count_sub.c.msg_count, 0).label("msg_count"),
            )
            .outerjoin(
                msg_count_sub,
                Conversation.id == msg_count_sub.c.conversation_id,
            )
            .order_by(Conversation.updated_at.desc(), Conversation.id.desc())
            .limit(limit)
            .offset(offset)
        )
        rows = self._session.execute(stmt).all()
        items = [(row[0], int(row[1])) for row in rows]
        return items, total

    def list_messages(
        self, *, conversation_id: UUID, limit: int, offset: int
    ) -> tuple[list[Message], int]:
        total = self.count_messages(conversation_id)
        stmt = (
            select(Message)
            .where(Message.conversation_id == conversation_id)
            .order_by(Message.created_at.asc(), Message.id.asc())
            .limit(limit)
            .offset(offset)
        )
        messages = list(self._session.scalars(stmt).all())
        return messages, total

    def get_recent_completed_messages(
        self, *, conversation_id: UUID, limit: int = 16
    ) -> list[Message]:
        stmt = (
            select(Message)
            .where(
                Message.conversation_id == conversation_id,
                Message.status == "completed",
            )
            .order_by(Message.created_at.desc(), Message.id.desc())
            .limit(limit)
        )
        newest_first = list(self._session.scalars(stmt).all())
        newest_first.reverse()
        return newest_first

    def add_message(
        self,
        *,
        conversation: Conversation,
        role: str,
        content: str,
        status: str = "completed",
        metadata: dict[str, Any] | None = None,
    ) -> Message:
        now = datetime.now(UTC)
        msg = Message(
            conversation_id=conversation.id,
            role=role,
            content=content,
            status=status,
            created_at=now,
            metadata_json=metadata,
        )
        conversation.updated_at = now
        self._session.add(msg)
        self._session.flush()
        return msg

    def delete_conversation(self, conversation_id: UUID) -> bool:
        """Delete a conversation and cascade-delete its messages."""
        convo = self.get_conversation(conversation_id)
        if convo is None:
            return False
        self._session.delete(convo)
        self._session.flush()
        return True
