"""Career memory: durable facts the user stated in chat, kept only once approved.

The assistant proposes memories (pending); the user's decision makes them active or rejected.
Changing an active memory's kind or content needs another approval. Only active memories are
used as context for later answers.
"""

from typing import Literal, get_args

from sqlalchemy import ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, UUIDPk, enum_check

MemoryKind = Literal["goal", "preference", "constraint", "fact"]
MEMORY_KINDS: tuple[str, ...] = get_args(MemoryKind)
MemoryStatus = Literal["pending", "active", "rejected", "archived", "expired"]
MEMORY_STATUSES: tuple[str, ...] = get_args(MemoryStatus)
MAX_MEMORY_LENGTH = 300


class CareerMemory(TimestampMixin, Base):
    __tablename__ = "career_memories"
    __table_args__ = (enum_check("kind", MEMORY_KINDS), enum_check("status", MEMORY_STATUSES))

    id: Mapped[UUIDPk]
    kind: Mapped[str] = mapped_column(String(20))
    content: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), default="pending", server_default="pending")
    version: Mapped[int] = mapped_column(default=1, server_default="1")
    # Where it was proposed: the run that paused for it and the message it was taken from.
    source_run_id: Mapped[str | None] = mapped_column(
        ForeignKey("agent_runs.id", ondelete="SET NULL"), index=True
    )
    source_message_id: Mapped[str | None] = mapped_column(
        ForeignKey("conversation_messages.id", ondelete="SET NULL")
    )
