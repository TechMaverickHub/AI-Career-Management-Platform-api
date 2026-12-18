"""Assistant conversations, agent runs and their step-by-step audit.

Messages are stored here, on this machine only: conversation history is never sent to an LLM.
Run audit rows hold references (`conversation_messages:{id}`), never prompt or answer text.
"""

from datetime import datetime
from typing import Any, Literal, get_args

from sqlalchemy import JSON, ForeignKey, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin, UUIDPk, enum_check, utc_now

MessageRole = Literal["user", "assistant"]
MESSAGE_ROLES: tuple[str, ...] = get_args(MessageRole)
RunStatus = Literal["running", "completed", "failed", "awaiting_approval"]
RUN_STATUSES: tuple[str, ...] = get_args(RunStatus)


class Conversation(TimestampMixin, Base):
    __tablename__ = "conversations"

    id: Mapped[UUIDPk]
    title: Mapped[str] = mapped_column(String(120))

    messages: Mapped[list["ConversationMessage"]] = relationship(
        back_populates="conversation",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="ConversationMessage.created_at, ConversationMessage.id",
    )


class AgentRun(Base):
    __tablename__ = "agent_runs"
    __table_args__ = (enum_check("status", RUN_STATUSES),)

    id: Mapped[UUIDPk]
    conversation_id: Mapped[str | None] = mapped_column(
        ForeignKey("conversations.id", ondelete="SET NULL"), index=True
    )
    agent_name: Mapped[str] = mapped_column(String(50))
    workflow_name: Mapped[str] = mapped_column(String(50))
    provider: Mapped[str | None] = mapped_column(String(50))
    model: Mapped[str | None] = mapped_column(String(100))
    prompt_version: Mapped[str | None] = mapped_column(String(100))
    status: Mapped[str] = mapped_column(String(20), default="running", server_default="running")
    intent: Mapped[str | None] = mapped_column(String(30))
    confidence: Mapped[int | None]
    started_at: Mapped[datetime] = mapped_column(default=utc_now)
    completed_at: Mapped[datetime | None]
    error_summary: Mapped[str | None] = mapped_column(String(500))
    # Set on a run that resumes a paused one (an approval decision, task 014b).
    resumed_from_run_id: Mapped[str | None] = mapped_column(
        ForeignKey("agent_runs.id", ondelete="SET NULL"), index=True
    )

    audit_logs: Mapped[list["AgentAuditLog"]] = relationship(
        back_populates="run",
        cascade="all, delete-orphan",
        passive_deletes=True,
        # Steps written in the same clock tick tie on timestamp and ids are random UUIDs, so
        # each step carries its number (task 022: SQLite's rowid did this, Postgres has none).
        order_by="AgentAuditLog.step",
        lazy="selectin",
    )


class ConversationMessage(Base):
    __tablename__ = "conversation_messages"
    __table_args__ = (enum_check("role", MESSAGE_ROLES),)

    id: Mapped[UUIDPk]
    conversation_id: Mapped[str] = mapped_column(
        ForeignKey("conversations.id", ondelete="CASCADE"), index=True
    )
    role: Mapped[str] = mapped_column(String(20))
    content: Mapped[str] = mapped_column(Text)
    # The run this message started (user) or came from (assistant).
    agent_run_id: Mapped[str | None] = mapped_column(
        ForeignKey("agent_runs.id", ondelete="SET NULL"), index=True
    )
    created_at: Mapped[datetime] = mapped_column(default=utc_now)

    conversation: Mapped[Conversation] = relationship(back_populates="messages")


class AgentAuditLog(Base):
    __tablename__ = "agent_audit_logs"
    __table_args__ = (UniqueConstraint("agent_run_id", "step"),)

    id: Mapped[UUIDPk]
    agent_run_id: Mapped[str] = mapped_column(
        ForeignKey("agent_runs.id", ondelete="CASCADE"), index=True
    )
    step: Mapped[int]  # 1, 2, ... within the run, in the order the steps happened
    event_type: Mapped[str] = mapped_column(String(50))
    sanitized_input_reference: Mapped[str | None] = mapped_column(String(100))
    sanitized_output_reference: Mapped[str | None] = mapped_column(String(100))
    sources: Mapped[list[str]] = mapped_column(JSON, default=list)
    validation_result: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    # "metadata" is reserved on declarative classes, so the attribute has another name.
    event_metadata: Mapped[dict[str, Any]] = mapped_column("metadata", JSON, default=dict)
    timestamp: Mapped[datetime] = mapped_column(default=utc_now)

    run: Mapped[AgentRun] = relationship(back_populates="audit_logs")
