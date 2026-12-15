"""Queries for sync events and the sync state row."""

from collections.abc import Sequence

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.sync import SyncEvent, SyncState

# Events still needing attention (the sync queue).
OPEN_STATUSES = ("pending", "conflict", "failed")


def add(session: Session, row: SyncEvent | SyncState) -> None:
    session.add(row)
    session.flush()


def get_event(session: Session, event_id: str) -> SyncEvent | None:
    return session.get(SyncEvent, event_id)


def get_by_key(session: Session, idempotency_key: str) -> SyncEvent | None:
    return session.scalar(select(SyncEvent).where(SyncEvent.idempotency_key == idempotency_key))


def open_conflict(session: Session, path: str) -> SyncEvent | None:
    return session.scalar(
        select(SyncEvent).where(
            SyncEvent.entity_id == path,
            SyncEvent.operation == "push",
            SyncEvent.sync_status == "conflict",
        )
    )


def open_events(session: Session, offset: int, limit: int) -> Sequence[SyncEvent]:
    return session.scalars(
        select(SyncEvent)
        .where(SyncEvent.sync_status.in_(OPEN_STATUSES))
        .order_by(SyncEvent.created_at.desc(), SyncEvent.id)
        .offset(offset)
        .limit(limit)
    ).all()


def count_open(session: Session) -> int:
    query = select(func.count()).where(SyncEvent.sync_status.in_(OPEN_STATUSES))
    return session.scalar(query.select_from(SyncEvent)) or 0


def count_by_status(session: Session) -> dict[str, int]:
    rows = session.execute(
        select(SyncEvent.sync_status, func.count()).group_by(SyncEvent.sync_status)
    ).all()
    return {status: count for status, count in rows}


def state(session: Session) -> SyncState | None:
    return session.scalar(select(SyncState))
