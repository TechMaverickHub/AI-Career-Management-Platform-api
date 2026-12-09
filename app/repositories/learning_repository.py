"""Queries for learning activities."""

from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy import Select, func, select
from sqlalchemy.orm import Session

from app.models.learning import LearningActivity

# Sort keys the API accepts. Titles sort case-insensitively; nulls go last.
_SORT_COLUMNS = {
    "updated_at": LearningActivity.updated_at,
    "activity": func.lower(LearningActivity.activity),
    "hours_spent": LearningActivity.hours_spent,
    "completed_at": LearningActivity.completed_at,
}


@dataclass(frozen=True)
class LearningFilters:
    status: str | None = None
    skill_id: str | None = None


def add(session: Session, activity: LearningActivity) -> None:
    session.add(activity)
    session.flush()


def get(session: Session, activity_id: str) -> LearningActivity | None:
    return session.get(LearningActivity, activity_id)


def _filtered(filters: LearningFilters) -> Select[tuple[LearningActivity]]:
    query = select(LearningActivity)
    if filters.status:
        query = query.where(LearningActivity.status == filters.status)
    if filters.skill_id:
        query = query.where(LearningActivity.skill_id == filters.skill_id)
    return query


def search(
    session: Session, filters: LearningFilters, sort: str, offset: int, limit: int
) -> Sequence[LearningActivity]:
    column = _SORT_COLUMNS[sort.removeprefix("-")]
    order = column.desc() if sort.startswith("-") else column.asc()
    query = _filtered(filters).order_by(order.nulls_last(), LearningActivity.id)
    return session.scalars(query.offset(offset).limit(limit)).all()


def count(session: Session, filters: LearningFilters) -> int:
    return session.scalar(select(func.count()).select_from(_filtered(filters).subquery())) or 0


def count_by_status(session: Session) -> dict[str, int]:
    rows = session.execute(
        select(LearningActivity.status, func.count()).group_by(LearningActivity.status)
    ).all()
    return {status: total for status, total in rows}


def total_hours(session: Session) -> float:
    return float(session.scalar(select(func.coalesce(func.sum(LearningActivity.hours_spent), 0))))
