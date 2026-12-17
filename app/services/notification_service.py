"""Storing notifications and marking them read.

`notify` is how any module adds a notification. With an idempotency key, a rerun of the same
scheduled work creates nothing new (architecture: Reliability).
"""

from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy.orm import Session

from app.core.exceptions import NotFoundError
from app.models.base import utc_now
from app.models.notification import Notification
from app.repositories import notifications_repository as repository
from app.repositories.notifications_repository import NotificationFilters
from app.schemas.notifications import NotificationSearchParams


@dataclass(frozen=True)
class NewNotification:
    notification_type: str
    title: str
    message: str
    priority: str = "normal"
    entity_type: str | None = None
    entity_id: str | None = None
    idempotency_key: str | None = None


def notify(session: Session, new: NewNotification) -> Notification | None:
    """Add a notification; None if its idempotency key was already used. Does not commit."""
    if new.idempotency_key and repository.key_exists(session, new.idempotency_key):
        return None
    notification = Notification(
        notification_type=new.notification_type,
        title=new.title,
        message=new.message,
        priority=new.priority,
        entity_type=new.entity_type,
        entity_id=new.entity_id,
        idempotency_key=new.idempotency_key,
    )
    repository.add(session, notification)
    return notification


def mark_read(session: Session, notification_id: str) -> Notification:
    notification = repository.get(session, notification_id)
    if notification is None:
        raise NotFoundError("Notification")
    # Keep the first read time, so a retried request changes nothing.
    if notification.read_at is None:
        notification.read_at = utc_now()
        session.commit()
    return notification


def mark_all_read(session: Session) -> int:
    updated = repository.mark_all_read(session, utc_now())
    session.commit()
    return updated


def search_notifications(
    session: Session, params: NotificationSearchParams
) -> tuple[Sequence[Notification], int]:
    filters = NotificationFilters(
        read=params.read, priority=params.priority, notification_type=params.notification_type
    )
    found = repository.search(session, filters, params.offset, params.page_size)
    return found, repository.count(session, filters)


def count_unread(session: Session) -> int:
    return repository.count(session, NotificationFilters(read=False))
