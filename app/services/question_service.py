"""The question bank and its revision schedule.

"knew" moves a card up one box and waits that box's interval; "forgot" returns it to box 0,
due tomorrow. Only a due card can be reviewed, so a retried request cannot move it twice.
"""

from collections.abc import Sequence
from datetime import timedelta
from typing import Any

from sqlalchemy.orm import Session

from app.core.exceptions import ConflictError, NotFoundError
from app.models.base import utc_now
from app.models.question import INTERVAL_DAYS, Question, ReviewResult, today
from app.models.skill import Skill
from app.repositories import questions_repository as repository
from app.repositories.questions_repository import QuestionFilters
from app.schemas.questions import QuestionCreate, QuestionSearchParams, QuestionUpdate
from app.services import audit_service, interview_service, project_service, skill_service


def create_question(session: Session, data: QuestionCreate) -> Question:
    _check_interview(session, data.interview_id)
    _check_project(session, data.project_id)
    question = Question(
        question=data.question,
        answer=data.answer,
        skill=_skill(session, data.skill_id),
        interview_id=data.interview_id,
        project_id=data.project_id,
    )
    repository.add(session, question)
    _record(session, question.id, "added", "Question added.", {})
    session.commit()
    return question


def update_question(session: Session, question_id: str, data: QuestionUpdate) -> Question:
    question = get_question(session, question_id)
    changes = data.model_dump(exclude_unset=True)
    _check_interview(session, changes.get("interview_id"))
    _check_project(session, changes.get("project_id"))
    if "skill_id" in changes:
        question.skill = _skill(session, changes.pop("skill_id"))
    for field, value in changes.items():
        setattr(question, field, value)
    fields = {"fields": sorted(data.model_fields_set)}
    _record(session, question.id, "updated", "Question updated.", fields)
    session.commit()
    return question


def delete_question(session: Session, question_id: str) -> None:
    question = get_question(session, question_id)
    _record(session, question.id, "deleted", "Question deleted.", {})
    repository.delete(session, question)
    session.commit()


def review_question(session: Session, question_id: str, result: ReviewResult) -> Question:
    question = get_question(session, question_id)
    if question.due_on > today():
        raise ConflictError("This question is not due for revision yet.")
    if result == "knew":
        question.box = min(question.box + 1, len(INTERVAL_DAYS))
        wait = INTERVAL_DAYS[question.box - 1]
    else:
        question.box = 0
        question.forgot_count += 1
        wait = 1
    question.due_on = today() + timedelta(days=wait)
    question.review_count += 1
    question.last_reviewed_at = utc_now()
    _record(session, question.id, "reviewed", "Question reviewed.", {"result": result})
    session.commit()
    return question


def get_question(session: Session, question_id: str) -> Question:
    question = repository.get(session, question_id)
    if question is None:
        raise NotFoundError("Question")
    return question


def search_questions(
    session: Session, params: QuestionSearchParams
) -> tuple[Sequence[Question], int]:
    filters = QuestionFilters(
        today=today(),
        due=params.due,
        skill_id=params.skill_id,
        interview_id=params.interview_id,
        project_id=params.project_id,
        q=params.q,
    )
    found = repository.search(session, filters, params.sort, params.offset, params.page_size)
    return found, repository.count(session, filters)


def _skill(session: Session, skill_id: str | None) -> Skill | None:
    return skill_service.get_skill(session, skill_id) if skill_id else None


def _check_interview(session: Session, interview_id: str | None) -> None:
    if interview_id:
        interview_service.get_interview(session, interview_id)


def _check_project(session: Session, project_id: str | None) -> None:
    if project_id:
        project_service.get_project(session, project_id)


def _record(
    session: Session, question_id: str, action: str, summary: str, metadata: dict[str, Any]
) -> None:
    # Field names and results only: the text is the user's.
    audit_service.record_event(
        session,
        f"question.{action}",
        summary,
        entity_type="question",
        entity_id=question_id,
        metadata=metadata,
    )
