"""Queries for applications."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date

from sqlalchemy import Select, func, select
from sqlalchemy.orm import Session

from app.models.application import Application
from app.models.company import Company

# Sort keys the API accepts. Role sorts case-insensitively; null dates go last.
_SORT_COLUMNS = {
    "updated_at": Application.updated_at,
    "application_date": Application.application_date,
    "next_follow_up": Application.next_follow_up,
    "role": func.lower(Application.role),
}


@dataclass(frozen=True)
class ApplicationFilters:
    status: str | None = None
    company: str | None = None
    # When set: follow-up on or before this date, in one of these (open) statuses.
    follow_up_by: date | None = None
    open_statuses: tuple[str, ...] = ()


def add(session: Session, application: Application) -> None:
    session.add(application)
    session.flush()


def delete(session: Session, application: Application) -> None:
    session.delete(application)
    session.flush()


def get(session: Session, application_id: str) -> Application | None:
    return session.get(Application, application_id)


def get_by_job(session: Session, job_id: str) -> Application | None:
    return session.scalar(select(Application).where(Application.job_id == job_id))


def _filtered(filters: ApplicationFilters) -> Select[tuple[Application]]:
    query = select(Application).join(Application.company)
    if filters.status:
        query = query.where(Application.status == filters.status)
    if filters.company:
        query = query.where(Company.name.icontains(filters.company, autoescape=True))
    if filters.follow_up_by is not None:
        query = query.where(
            Application.next_follow_up <= filters.follow_up_by,
            Application.status.in_(filters.open_statuses),
        )
    return query


def search(
    session: Session, filters: ApplicationFilters, sort: str, offset: int, limit: int
) -> Sequence[Application]:
    column = _SORT_COLUMNS[sort.removeprefix("-")]
    order = column.desc() if sort.startswith("-") else column.asc()
    query = _filtered(filters).order_by(order.nulls_last(), Application.id)
    return session.scalars(query.offset(offset).limit(limit)).all()


def count(session: Session, filters: ApplicationFilters) -> int:
    return session.scalar(select(func.count()).select_from(_filtered(filters).subquery())) or 0


def find_all(session: Session, filters: ApplicationFilters) -> Sequence[Application]:
    return session.scalars(_filtered(filters).order_by(Application.id)).unique().all()


def count_by_status(session: Session) -> dict[str, int]:
    rows = session.execute(
        select(Application.status, func.count()).group_by(Application.status)
    ).all()
    return {status: total for status, total in rows}
