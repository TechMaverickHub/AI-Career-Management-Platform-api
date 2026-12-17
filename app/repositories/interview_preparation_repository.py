"""Queries for interview preparations."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.interview_preparation import InterviewPreparation


def add(session: Session, preparation: InterviewPreparation) -> None:
    session.add(preparation)
    session.flush()


def latest(session: Session, interview_id: str) -> InterviewPreparation | None:
    return session.scalars(
        select(InterviewPreparation)
        .where(InterviewPreparation.interview_id == interview_id)
        .order_by(InterviewPreparation.created_at.desc(), InterviewPreparation.id.desc())
        .limit(1)
    ).first()
