"""Queries for learning roadmaps."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.learning_roadmap import LearningRoadmap


def add(session: Session, roadmap: LearningRoadmap) -> None:
    session.add(roadmap)
    session.flush()


def get(session: Session, roadmap_id: str) -> LearningRoadmap | None:
    return session.get(LearningRoadmap, roadmap_id)


def current(session: Session) -> LearningRoadmap | None:
    return session.scalars(
        select(LearningRoadmap)
        .order_by(LearningRoadmap.created_at.desc(), LearningRoadmap.id.desc())
        .limit(1)
    ).first()
