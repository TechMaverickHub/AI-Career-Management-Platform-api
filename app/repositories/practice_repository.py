"""Queries for practice attempts."""

from collections.abc import Sequence
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.question import Question
from app.models.question_attempt import QuestionAttempt


def add(session: Session, attempt: QuestionAttempt) -> None:
    session.add(attempt)
    session.flush()


def get(session: Session, attempt_id: str) -> QuestionAttempt | None:
    return session.get(QuestionAttempt, attempt_id)


def for_question(
    session: Session, question_id: str, offset: int, limit: int
) -> Sequence[QuestionAttempt]:
    """Newest first."""
    query = select(QuestionAttempt).where(QuestionAttempt.question_id == question_id)
    query = query.order_by(QuestionAttempt.created_at.desc(), QuestionAttempt.id)
    return session.scalars(query.offset(offset).limit(limit)).all()


def count_for_question(session: Session, question_id: str) -> int:
    query = select(func.count(QuestionAttempt.id))
    return session.scalar(query.where(QuestionAttempt.question_id == question_id)) or 0


def ratings_since(
    session: Session,
    since: datetime,
    question_id: str | None,
    skill_id: str | None,
    project_id: str | None,
) -> Sequence[tuple[datetime, int | None]]:
    query = select(QuestionAttempt.created_at, QuestionAttempt.rating).join(
        Question, Question.id == QuestionAttempt.question_id
    )
    query = query.where(QuestionAttempt.created_at >= since)
    if question_id:
        query = query.where(Question.id == question_id)
    if skill_id:
        query = query.where(Question.skill_id == skill_id)
    if project_id:
        query = query.where(Question.project_id == project_id)
    return [(row.created_at, row.rating) for row in session.execute(query)]
