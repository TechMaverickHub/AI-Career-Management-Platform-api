"""Queries for career memories and the approval drafts that point at them."""

from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy import Select, func, select, update
from sqlalchemy.orm import Session

from app.models.base import utc_now
from app.models.career_memory import CareerMemory
from app.models.profile_optimizer import ProfileRecommendation

SECTION = "career_memory"


@dataclass(frozen=True)
class MemoryFilters:
    status: str | None = None
    kind: str | None = None


def add(session: Session, memory: CareerMemory) -> None:
    session.add(memory)
    session.flush()


def get(session: Session, memory_id: str) -> CareerMemory | None:
    return session.get(CareerMemory, memory_id)


def with_status(session: Session, statuses: tuple[str, ...]) -> Sequence[CareerMemory]:
    query = (
        select(CareerMemory)
        .where(CareerMemory.status.in_(statuses))
        .order_by(CareerMemory.created_at, CareerMemory.id)
    )
    return session.scalars(query).all()


def _filtered(filters: MemoryFilters) -> Select[tuple[CareerMemory]]:
    query = select(CareerMemory)
    if filters.status:
        query = query.where(CareerMemory.status == filters.status)
    if filters.kind:
        query = query.where(CareerMemory.kind == filters.kind)
    return query


def search(
    session: Session, filters: MemoryFilters, offset: int, limit: int
) -> Sequence[CareerMemory]:
    query = _filtered(filters).order_by(CareerMemory.updated_at.desc(), CareerMemory.id)
    return session.scalars(query.offset(offset).limit(limit)).all()


def count(session: Session, filters: MemoryFilters) -> int:
    return session.scalar(select(func.count()).select_from(_filtered(filters).subquery())) or 0


def pending_for_run(session: Session, run_id: str) -> int:
    query = select(func.count()).where(
        CareerMemory.source_run_id == run_id, CareerMemory.status == "pending"
    )
    return session.scalar(query) or 0


def pending_recommendation_ids(session: Session, memory_ids: list[str]) -> dict[str, str]:
    """The pending approval draft of each memory that has one."""
    rows = session.execute(
        select(ProfileRecommendation.entity_id, ProfileRecommendation.id).where(
            ProfileRecommendation.section == SECTION,
            ProfileRecommendation.status == "pending",
            ProfileRecommendation.entity_id.in_(memory_ids),
        )
    ).all()
    return {entity_id: rec_id for entity_id, rec_id in rows}


def expire_unapproved(session: Session) -> int:
    """Pending memories whose proposal can no longer be decided become expired."""
    closed = select(ProfileRecommendation.entity_id).where(
        ProfileRecommendation.section == SECTION,
        ProfileRecommendation.status.in_(("expired", "superseded")),
    )
    result = session.execute(
        update(CareerMemory)
        .where(CareerMemory.status == "pending", CareerMemory.id.in_(closed))
        .values(status="expired", updated_at=utc_now())
    )
    return result.rowcount
