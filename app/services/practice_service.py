"""Answer practice: keep each attempt, ask for feedback, and report the weekly trend.

The attempt is committed before the provider is called, so a failed or exhausted provider
never loses what the user typed.
"""

from collections import defaultdict
from collections.abc import Mapping, Sequence
from datetime import UTC, date, datetime, time, timedelta
from typing import Any

from sqlalchemy.orm import Session

from app.agents import answer_coach
from app.core.exceptions import NotFoundError, ProviderQuotaExceededError, ProviderUnavailableError
from app.integrations.llm.base import LLMProvider
from app.models.question import Question, today
from app.models.question_attempt import QuestionAttempt
from app.repositories import practice_repository as repository
from app.schemas.common import PageParams
from app.schemas.practice import ProgressParams, WeekProgress
from app.services import audit_service, project_service, question_service


def create_attempt(
    session: Session, providers: Mapping[str, LLMProvider], question_id: str, answer: str
) -> tuple[QuestionAttempt, str | None]:
    """The saved attempt, and the error code if no feedback could be had."""
    question = question_service.get_question(session, question_id)
    facts = _facts(session, question, answer)
    attempt = QuestionAttempt(question_id=question.id, answer=answer)
    repository.add(session, attempt)
    _record(session, attempt, "attempted", "Practice answer saved.", {})
    session.commit()
    try:
        result = answer_coach.review(session, providers, facts)
    except (ProviderUnavailableError, ProviderQuotaExceededError) as exc:
        return attempt, exc.code
    attempt.feedback = result.value.model_dump()
    metadata = {"provider": result.provider}
    _record(session, attempt, "feedback_added", "Practice feedback added.", metadata)
    session.commit()
    return attempt, None


def rate_attempt(
    session: Session, question_id: str, attempt_id: str, rating: int
) -> QuestionAttempt:
    attempt = repository.get(session, attempt_id)
    if attempt is None or attempt.question_id != question_id:
        raise NotFoundError("Attempt")
    attempt.rating = rating
    _record(session, attempt, "rated", "Practice answer rated.", {"rating": rating})
    session.commit()
    return attempt


def list_attempts(
    session: Session, question_id: str, params: PageParams
) -> tuple[Sequence[QuestionAttempt], int]:
    question_service.get_question(session, question_id)
    found = repository.for_question(session, question_id, params.offset, params.page_size)
    return found, repository.count_for_question(session, question_id)


def progress(session: Session, params: ProgressParams) -> list[WeekProgress]:
    """Oldest first; weeks with no attempts are left out."""
    first_week = _monday(today()) - timedelta(weeks=params.weeks - 1)
    rows = repository.ratings_since(
        session,
        datetime.combine(first_week, time.min, UTC),
        params.question_id,
        params.skill_id,
        params.project_id,
    )
    weeks: dict[date, list[int | None]] = defaultdict(list)
    for created_at, rating in rows:
        weeks[_monday(created_at.date())].append(rating)
    return [_week(start, ratings) for start, ratings in sorted(weeks.items())]


def _week(start: date, ratings: list[int | None]) -> WeekProgress:
    rated = [r for r in ratings if r is not None]
    average = round(sum(rated) / len(rated), 2) if rated else None
    return WeekProgress(week_start=start, attempts=len(ratings), average_rating=average)


def _monday(day: date) -> date:
    return day - timedelta(days=day.weekday())


def _facts(session: Session, question: Question, answer: str) -> dict[str, Any]:
    project = None
    if question.project_id:
        found = project_service.get_project(session, question.project_id)
        project = {
            "name": found.name,
            "role": found.role,
            "description": found.description,
            "tech_stack": found.tech_stack,
        }
    return {
        "question": question.question,
        "reference_answer": question.answer,
        "skill": question.skill.name if question.skill else None,
        "project": project,
        "practice_answer": answer,
    }


def _record(
    session: Session,
    attempt: QuestionAttempt,
    action: str,
    summary: str,
    metadata: dict[str, Any],
) -> None:
    # Ids, provider and rating only: the text is the user's.
    audit_service.record_event(
        session,
        f"practice.{action}",
        summary,
        entity_type="question",
        entity_id=attempt.question_id,
        metadata={"attempt_id": attempt.id} | metadata,
    )
