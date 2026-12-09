"""Queries for audit events."""

from collections.abc import Sequence
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.audit import AuditEvent


def add(session: Session, event: AuditEvent) -> None:
    session.add(event)
    session.flush()


def list_events(session: Session, offset: int, limit: int) -> Sequence[AuditEvent]:
    query = (
        select(AuditEvent)
        .order_by(AuditEvent.created_at.desc(), AuditEvent.id.desc())
        .offset(offset)
        .limit(limit)
    )
    return session.scalars(query).all()


def count_events(session: Session, since: datetime | None = None) -> int:
    query = select(func.count()).select_from(AuditEvent)
    if since is not None:
        query = query.where(AuditEvent.created_at >= since)
    return session.scalar(query) or 0


def last_event_at(session: Session, event_type: str) -> datetime | None:
    return session.scalar(
        select(func.max(AuditEvent.created_at)).where(AuditEvent.event_type == event_type)
    )
