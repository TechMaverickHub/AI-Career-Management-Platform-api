"""Queries for notifications."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import Select, func, select, update
from sqlalchemy.orm import Session

from app.models.notification import Notification


@dataclass(frozen=True)
class NotificationFilters:
    read: bool | None = None
    priority: str | None = None
    notification_type: str | None = None


def add(session: Session, notification: Notification) -> None:
    session.add(notification)
    session.flush()


def get(session: Session, notification_id: str) -> Notification | None:
    return session.get(Notification, notification_id)


def key_exists(session: Session, idempotency_key: str) -> bool:
    query = select(Notification.id).where(Notification.idempotency_key == idempotency_key)
    return session.scalar(query) is not None


def _filtered(filters: NotificationFilters) -> Select[tuple[Notification]]:
    query = select(Notification)
    if filters.read is not None:
        is_read = Notification.read_at.is_not(None)
        query = query.where(is_read if filters.read else ~is_read)
    if filters.priority:
        query = query.where(Notification.priority == filters.priority)
    if filters.notification_type:
        query = query.where(Notification.notification_type == filters.notification_type)
    return query


def search(
    session: Session, filters: NotificationFilters, offset: int, limit: int
) -> Sequence[Notification]:
    # Newest first; id breaks ties between notifications made in one run.
    query = _filtered(filters).order_by(Notification.created_at.desc(), Notification.id)
    return session.scalars(query.offset(offset).limit(limit)).all()


def count(session: Session, filters: NotificationFilters) -> int:
    return session.scalar(select(func.count()).select_from(_filtered(filters).subquery())) or 0


def mark_all_read(session: Session, read_at: datetime) -> int:
    result = session.execute(
        update(Notification).where(Notification.read_at.is_(None)).values(read_at=read_at)
    )
    return result.rowcount


def undelivered_to_telegram(session: Session, since: datetime) -> Sequence[Notification]:
    """Unread notifications from `since` on that no Telegram digest has carried yet."""
    return session.scalars(
        select(Notification)
        .where(
            Notification.read_at.is_(None),
            Notification.telegram_sent_at.is_(None),
            Notification.created_at >= since,
        )
        .order_by(Notification.created_at)
    ).all()
