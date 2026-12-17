"""Queries for interviews."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import Select, func, select
from sqlalchemy.orm import Session

from app.models.interview import Interview

# Sort keys the API accepts; unscheduled interviews go last either way.
_SORT_COLUMNS = {
    "scheduled_at": Interview.scheduled_at,
    "round": Interview.round,
    "updated_at": Interview.updated_at,
}


@dataclass(frozen=True)
class InterviewFilters:
    application_id: str | None = None
    interview_type: str | None = None
    upcoming_from: datetime | None = None  # scheduled at or after this moment


def add(session: Session, interview: Interview) -> None:
    session.add(interview)
    session.flush()


def get(session: Session, interview_id: str) -> Interview | None:
    return session.get(Interview, interview_id)


def get_by_round(session: Session, application_id: str, round_number: int) -> Interview | None:
    return session.scalar(
        select(Interview).where(
            Interview.application_id == application_id, Interview.round == round_number
        )
    )


def _filtered(filters: InterviewFilters) -> Select[tuple[Interview]]:
    query = select(Interview)
    if filters.application_id:
        query = query.where(Interview.application_id == filters.application_id)
    if filters.interview_type:
        query = query.where(Interview.interview_type == filters.interview_type)
    if filters.upcoming_from is not None:
        query = query.where(Interview.scheduled_at >= filters.upcoming_from)
    return query


def search(
    session: Session, filters: InterviewFilters, sort: str, offset: int, limit: int
) -> Sequence[Interview]:
    column = _SORT_COLUMNS[sort.removeprefix("-")]
    order = column.desc() if sort.startswith("-") else column.asc()
    query = _filtered(filters).order_by(order.nulls_last(), Interview.id)
    return session.scalars(query.offset(offset).limit(limit)).unique().all()


def count(session: Session, filters: InterviewFilters) -> int:
    return session.scalar(select(func.count()).select_from(_filtered(filters).subquery())) or 0


def scheduled_between(session: Session, start: datetime, end: datetime) -> Sequence[Interview]:
    query = (
        select(Interview)
        .where(Interview.scheduled_at >= start, Interview.scheduled_at < end)
        .order_by(Interview.scheduled_at, Interview.id)
    )
    return session.scalars(query).unique().all()


def next_scheduled_at(session: Session, now: datetime) -> datetime | None:
    return session.scalar(
        select(func.min(Interview.scheduled_at)).where(Interview.scheduled_at >= now)
    )
