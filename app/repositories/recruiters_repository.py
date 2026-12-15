"""Queries for recruiters and their interactions."""

from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy import Select, func, select
from sqlalchemy.orm import Session

from app.models.company import Company
from app.models.recruiter import Recruiter, RecruiterInteraction

# Sort keys the API accepts. Name sorts case-insensitively; never-contacted go last.
_SORT_COLUMNS = {
    "name": func.lower(Recruiter.name),
    "last_contacted_at": Recruiter.last_contacted_at,
    "updated_at": Recruiter.updated_at,
}


@dataclass(frozen=True)
class RecruiterFilters:
    q: str | None = None
    company: str | None = None


def add(session: Session, row: Recruiter | RecruiterInteraction) -> None:
    session.add(row)
    session.flush()


def get(session: Session, recruiter_id: str) -> Recruiter | None:
    return session.get(Recruiter, recruiter_id)


def _filtered(filters: RecruiterFilters) -> Select[tuple[Recruiter]]:
    # Outer join: recruiters without a company must still be listed.
    query = select(Recruiter).outerjoin(Recruiter.company)
    if filters.q:
        query = query.where(Recruiter.name.icontains(filters.q, autoescape=True))
    if filters.company:
        query = query.where(Company.name.icontains(filters.company, autoescape=True))
    return query


def search(
    session: Session, filters: RecruiterFilters, sort: str, offset: int, limit: int
) -> Sequence[Recruiter]:
    column = _SORT_COLUMNS[sort.removeprefix("-")]
    order = column.desc() if sort.startswith("-") else column.asc()
    query = _filtered(filters).order_by(order.nulls_last(), Recruiter.id)
    return session.scalars(query.offset(offset).limit(limit)).all()


def count(session: Session, filters: RecruiterFilters) -> int:
    return session.scalar(select(func.count()).select_from(_filtered(filters).subquery())) or 0


def get_interaction(
    session: Session, recruiter_id: str, interaction_id: str
) -> RecruiterInteraction | None:
    interaction = session.get(RecruiterInteraction, interaction_id)
    return interaction if interaction and interaction.recruiter_id == recruiter_id else None


def list_interactions(
    session: Session, recruiter_id: str, offset: int, limit: int
) -> Sequence[RecruiterInteraction]:
    query = (
        select(RecruiterInteraction)
        .where(RecruiterInteraction.recruiter_id == recruiter_id)
        .order_by(RecruiterInteraction.interaction_date.desc(), RecruiterInteraction.id)
        .offset(offset)
        .limit(limit)
    )
    return session.scalars(query).all()


def count_interactions(session: Session, recruiter_id: str) -> int:
    query = select(func.count()).where(RecruiterInteraction.recruiter_id == recruiter_id)
    return session.scalar(query) or 0
