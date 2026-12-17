"""GitHub synchronisation records (task 018).

Every push or pull is a sync event with a unique idempotency key, so a rerun finds the key
and does nothing. Conflicts keep what is needed to resolve them, never record content.
"""

from datetime import datetime
from typing import Any, Literal, get_args

from sqlalchemy import JSON, String
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, UUIDPk, enum_check, utc_now

SyncStatus = Literal["pending", "synced", "conflict", "failed"]
SYNC_STATUSES: tuple[str, ...] = get_args(SyncStatus)
SyncOperation = Literal["push", "pull"]
SYNC_OPERATIONS: tuple[str, ...] = get_args(SyncOperation)


class SyncEvent(Base):
    __tablename__ = "sync_events"
    __table_args__ = (
        enum_check("operation", SYNC_OPERATIONS),
        enum_check("sync_status", SYNC_STATUSES),
    )

    id: Mapped[UUIDPk]
    # push: entity_type "sync_file", entity_id the path; pull: the recommendation decided.
    entity_type: Mapped[str] = mapped_column(String(50))
    entity_id: Mapped[str] = mapped_column(String(200))
    operation: Mapped[str] = mapped_column(String(10))
    idempotency_key: Mapped[str] = mapped_column(String(300), unique=True)
    sync_status: Mapped[str] = mapped_column(
        String(20), default="pending", server_default="pending", index=True
    )
    # conflict: {path, remote_sha}; failed: {error}. Never file content.
    conflict_data: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(default=utc_now, index=True)
    synchronized_at: Mapped[datetime | None]


class SyncState(Base):
    """One row: when sync last ran and the sha this app last wrote per path."""

    __tablename__ = "sync_state"

    id: Mapped[UUIDPk]
    last_push_at: Mapped[datetime | None]
    last_pull_at: Mapped[datetime | None]
    written_shas: Mapped[dict[str, str]] = mapped_column(JSON, default=dict)
