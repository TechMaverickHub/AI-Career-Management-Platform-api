"""Queries for assistant conversations and their messages."""

from collections.abc import Sequence

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.agent import Conversation, ConversationMessage


def add(session: Session, row: Conversation | ConversationMessage) -> None:
    session.add(row)
    session.flush()


def get(session: Session, conversation_id: str) -> Conversation | None:
    return session.get(Conversation, conversation_id)


def search(session: Session, offset: int, limit: int) -> Sequence[tuple[Conversation, int]]:
    """Conversations, most recently active first, with their message counts."""
    counts = (
        select(ConversationMessage.conversation_id, func.count().label("n"))
        .group_by(ConversationMessage.conversation_id)
        .subquery()
    )
    query = (
        select(Conversation, func.coalesce(counts.c.n, 0))
        .outerjoin(counts, counts.c.conversation_id == Conversation.id)
        .order_by(Conversation.updated_at.desc(), Conversation.id)
        .offset(offset)
        .limit(limit)
    )
    return [(conversation, count) for conversation, count in session.execute(query).all()]


def count(session: Session) -> int:
    return session.scalar(select(func.count()).select_from(Conversation)) or 0
