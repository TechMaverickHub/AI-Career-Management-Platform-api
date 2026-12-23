"""Queries for the question bank."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date

from sqlalchemy import Select, func, select
from sqlalchemy.orm import Session

from app.models.question import Question

_SORT_COLUMNS = {
    "due_on": Question.due_on,
    "created_at": Question.created_at,
    "forgot_count": Question.forgot_count,
}


@dataclass(frozen=True)
class QuestionFilters:
    today: date
    due: bool | None = None
    skill_id: str | None = None
    interview_id: str | None = None
    project_id: str | None = None
    q: str | None = None


def add(session: Session, question: Question) -> None:
    session.add(question)
    session.flush()


def get(session: Session, question_id: str) -> Question | None:
    return session.get(Question, question_id)


def texts_for_project(session: Session, project_id: str) -> Sequence[str]:
    """Newest first."""
    query = select(Question.question).where(Question.project_id == project_id)
    return session.scalars(query.order_by(Question.created_at.desc())).all()


def delete(session: Session, question: Question) -> None:
    session.delete(question)
    session.flush()


def _filtered(filters: QuestionFilters) -> Select[tuple[Question]]:
    query = select(Question)
    if filters.due is not None:
        is_due = Question.due_on <= filters.today
        query = query.where(is_due if filters.due else ~is_due)
    if filters.skill_id:
        query = query.where(Question.skill_id == filters.skill_id)
    if filters.interview_id:
        query = query.where(Question.interview_id == filters.interview_id)
    if filters.project_id:
        query = query.where(Question.project_id == filters.project_id)
    if filters.q:
        query = query.where(
            Question.question.icontains(filters.q, autoescape=True)
            | Question.answer.icontains(filters.q, autoescape=True)
        )
    return query


def search(
    session: Session, filters: QuestionFilters, sort: str, offset: int, limit: int
) -> Sequence[Question]:
    column = _SORT_COLUMNS[sort.removeprefix("-")]
    order = column.desc() if sort.startswith("-") else column.asc()
    # Ties (many cards share a date) go oldest first, so pages are stable.
    query = _filtered(filters).order_by(order, Question.created_at, Question.id)
    return session.scalars(query.offset(offset).limit(limit)).all()


def count(session: Session, filters: QuestionFilters) -> int:
    return session.scalar(select(func.count()).select_from(_filtered(filters).subquery())) or 0
