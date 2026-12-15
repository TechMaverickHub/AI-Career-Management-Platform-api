"""Queries for skills and their evidence."""

from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy import Select, func, select
from sqlalchemy.orm import Session

from app.models.skill import Skill, SkillEvidence

_EVIDENCE_COUNT = func.count(SkillEvidence.id).label("evidence_count")
# Sort keys the API accepts. Name sorts case-insensitively.
_SORT_COLUMNS = {
    "name": func.lower(Skill.name),
    "updated_at": Skill.updated_at,
    "evidence_count": _EVIDENCE_COUNT,
}


@dataclass(frozen=True)
class SkillFilters:
    q: str | None = None
    category: str | None = None
    verification_status: str | None = None


def add(session: Session, row: Skill | SkillEvidence) -> None:
    session.add(row)
    session.flush()


def get(session: Session, skill_id: str) -> Skill | None:
    return session.get(Skill, skill_id)


def get_by_key(session: Session, name_key: str) -> Skill | None:
    return session.scalar(select(Skill).where(Skill.name_key == name_key))


def all_skills(session: Session) -> Sequence[Skill]:
    return session.scalars(select(Skill).order_by(Skill.name_key)).all()


def all_names(session: Session) -> Sequence[str]:
    return session.scalars(select(Skill.name).order_by(Skill.name_key)).all()


def _filtered(filters: SkillFilters) -> Select[tuple[Skill]]:
    query = select(Skill)
    if filters.q:
        query = query.where(Skill.name.icontains(filters.q, autoescape=True))
    if filters.category:
        query = query.where(func.lower(Skill.category) == filters.category.lower())
    if filters.verification_status:
        query = query.where(Skill.verification_status == filters.verification_status)
    return query


def search(
    session: Session, filters: SkillFilters, sort: str, offset: int, limit: int
) -> Sequence[tuple[Skill, int]]:
    """Skills with their evidence counts, in one query (outer join, grouped by skill)."""
    column = _SORT_COLUMNS[sort.removeprefix("-")]
    order = column.desc() if sort.startswith("-") else column.asc()
    query = (
        _filtered(filters)
        .add_columns(_EVIDENCE_COUNT)
        .outerjoin(SkillEvidence, SkillEvidence.skill_id == Skill.id)
        .group_by(Skill.id)
        .order_by(order, Skill.id)
        .offset(offset)
        .limit(limit)
    )
    return [(skill, count) for skill, count in session.execute(query).all()]


def count(session: Session, filters: SkillFilters) -> int:
    return session.scalar(select(func.count()).select_from(_filtered(filters).subquery())) or 0


def count_evidence(session: Session, skill_id: str) -> int:
    query = select(func.count()).where(SkillEvidence.skill_id == skill_id)
    return session.scalar(query) or 0


def count_by_status(session: Session) -> dict[str, int]:
    rows = session.execute(
        select(Skill.verification_status, func.count()).group_by(Skill.verification_status)
    ).all()
    return {status: total for status, total in rows}
