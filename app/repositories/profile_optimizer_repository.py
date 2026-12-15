"""Queries for profile recommendations, decisions and the update queue."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import Select, func, select, update
from sqlalchemy.orm import Session

from app.models.profile_optimizer import (
    ProfileApproval,
    ProfileRecommendation,
    ProfileUpdateQueueItem,
)


@dataclass(frozen=True)
class RecommendationFilters:
    status: str | None = None
    section: str | None = None


def add(
    session: Session, row: ProfileRecommendation | ProfileApproval | ProfileUpdateQueueItem
) -> None:
    session.add(row)
    session.flush()


def get(session: Session, recommendation_id: str) -> ProfileRecommendation | None:
    return session.get(ProfileRecommendation, recommendation_id)


def pending(
    session: Session, section: str, entity_id: str | None = None
) -> Sequence[ProfileRecommendation]:
    query = select(ProfileRecommendation).where(
        ProfileRecommendation.section == section, ProfileRecommendation.status == "pending"
    )
    if entity_id is not None:
        query = query.where(ProfileRecommendation.entity_id == entity_id)
    return session.scalars(query).all()


def last_approved_content(session: Session, section: str) -> str | None:
    return session.scalar(
        select(ProfileRecommendation.suggested_content)
        .where(ProfileRecommendation.section == section, ProfileRecommendation.status == "approved")
        .order_by(ProfileRecommendation.updated_at.desc(), ProfileRecommendation.id.desc())
        .limit(1)
    )


def expire_pending(session: Session, now: datetime) -> int:
    result = session.execute(
        update(ProfileRecommendation)
        .where(ProfileRecommendation.status == "pending", ProfileRecommendation.expires_at < now)
        .values(status="expired", updated_at=now)
    )
    return result.rowcount


def _filtered(filters: RecommendationFilters) -> Select[tuple[ProfileRecommendation]]:
    query = select(ProfileRecommendation)
    if filters.status:
        query = query.where(ProfileRecommendation.status == filters.status)
    if filters.section:
        query = query.where(ProfileRecommendation.section == filters.section)
    return query


def search(
    session: Session, filters: RecommendationFilters, offset: int, limit: int
) -> Sequence[ProfileRecommendation]:
    query = _filtered(filters).order_by(
        ProfileRecommendation.created_at.desc(), ProfileRecommendation.id
    )
    return session.scalars(query.offset(offset).limit(limit)).all()


def count(session: Session, filters: RecommendationFilters) -> int:
    return session.scalar(select(func.count()).select_from(_filtered(filters).subquery())) or 0


def queued_since(session: Session, since: datetime) -> int:
    query = select(func.count()).where(ProfileUpdateQueueItem.queued_at >= since)
    return session.scalar(query) or 0


def updates_with_status(
    session: Session, statuses: Sequence[str]
) -> Sequence[ProfileUpdateQueueItem]:
    return session.scalars(
        select(ProfileUpdateQueueItem)
        .where(ProfileUpdateQueueItem.status.in_(statuses))
        .order_by(ProfileUpdateQueueItem.created_at, ProfileUpdateQueueItem.id)
    ).all()
