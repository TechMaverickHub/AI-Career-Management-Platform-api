"""The audit log: what happened, in sanitized form."""

from datetime import datetime
from typing import Any

from sqlalchemy import JSON, String
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, UUIDPk, utc_now


class AuditEvent(Base):
    """One action. `summary` is a fixed sentence written by code; never user input."""

    __tablename__ = "audit_events"

    id: Mapped[UUIDPk]
    event_type: Mapped[str] = mapped_column(String(64))
    entity_type: Mapped[str | None] = mapped_column(String(64))
    entity_id: Mapped[str | None] = mapped_column(String(36))
    summary: Mapped[str] = mapped_column(String(300))
    # "metadata" is reserved on declarative classes, so the attribute has another name.
    event_metadata: Mapped[dict[str, Any]] = mapped_column("metadata", JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(default=utc_now, index=True)
