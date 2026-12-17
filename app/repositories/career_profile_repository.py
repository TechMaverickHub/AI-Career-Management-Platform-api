"""Queries for the career profile and its snapshots."""

from collections.abc import Sequence

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.career_profile import CareerProfile, ProfileSnapshot


def get_profile(session: Session) -> CareerProfile | None:
    return session.scalar(select(CareerProfile).limit(1))


def add(session: Session, row: CareerProfile | ProfileSnapshot) -> None:
    session.add(row)
    session.flush()


def get_latest_snapshot(session: Session) -> ProfileSnapshot | None:
    return session.scalar(
        select(ProfileSnapshot).order_by(ProfileSnapshot.profile_version.desc()).limit(1)
    )


def list_snapshots(session: Session, offset: int, limit: int) -> Sequence[ProfileSnapshot]:
    query = (
        select(ProfileSnapshot)
        .order_by(ProfileSnapshot.profile_version.desc())
        .offset(offset)
        .limit(limit)
    )
    return session.scalars(query).all()


def count_snapshots(session: Session) -> int:
    return session.scalar(select(func.count()).select_from(ProfileSnapshot)) or 0
