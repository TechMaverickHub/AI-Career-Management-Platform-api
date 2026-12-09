"""Recording and reading audit events.

Rules for callers: `summary` is a fixed sentence written in code, and `metadata` holds only
ids, versions and sources. Never usernames, passwords, salaries, contact details or user
text: the log is shown on the dashboard and kept indefinitely.
"""

from collections.abc import Sequence
from datetime import datetime
from typing import Any

from sqlalchemy.orm import Session

from app.models.audit import AuditEvent
from app.repositories import audit_repository


def record_event(
    session: Session,
    event_type: str,
    summary: str,
    *,
    entity_type: str | None = None,
    entity_id: str | None = None,
    metadata: dict[str, Any] | None = None,
) -> AuditEvent:
    """Add an event to the caller's transaction. Never commits: the event and the change it
    describes commit together or not at all."""
    event = AuditEvent(
        event_type=event_type,
        summary=summary,
        entity_type=entity_type,
        entity_id=entity_id,
        event_metadata=metadata or {},
    )
    audit_repository.add(session, event)
    return event


def list_events(session: Session, offset: int, limit: int) -> tuple[Sequence[AuditEvent], int]:
    return audit_repository.list_events(session, offset, limit), audit_repository.count_events(
        session
    )


def count_events_since(session: Session, since: datetime) -> int:
    return audit_repository.count_events(session, since)


def last_event_at(session: Session, event_type: str) -> datetime | None:
    return audit_repository.last_event_at(session, event_type)
