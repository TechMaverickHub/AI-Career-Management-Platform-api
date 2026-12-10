"""Interviews of an application.

Adding an interview does not move the application's status: status moves stay explicit
(PATCH /applications/{id}), so the pipeline only changes when the user says so.
"""

from collections.abc import Sequence
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy.orm import Session

from app.core.exceptions import ConflictError, NotFoundError
from app.models.base import utc_now
from app.models.interview import Interview
from app.repositories import interviews_repository as repository
from app.repositories.interviews_repository import InterviewFilters
from app.schemas.interviews import InterviewCreate, InterviewSearchParams, InterviewUpdate
from app.services import application_service, audit_service


def create_interview(session: Session, data: InterviewCreate) -> Interview:
    application = application_service.get_application(session, data.application_id)
    _check_round_free(session, application.id, data.round)
    interview = Interview(application=application, **data.model_dump(exclude={"application_id"}))
    repository.add(session, interview)
    metadata = {"interview_type": interview.interview_type, "round": interview.round}
    _record(session, interview.id, "created", "Interview added.", metadata)
    session.commit()
    return interview


def update_interview(session: Session, interview_id: str, data: InterviewUpdate) -> Interview:
    interview = get_interview(session, interview_id)
    changes = data.model_dump(exclude_unset=True)
    if "round" in changes:
        _check_round_free(session, interview.application_id, changes["round"], interview.id)
    for field, value in changes.items():
        setattr(interview, field, value)
    if changes:
        fields = {"fields": sorted(changes)}
        _record(session, interview.id, "updated", "Interview updated.", fields)
    session.commit()
    return interview


def get_interview(session: Session, interview_id: str) -> Interview:
    interview = repository.get(session, interview_id)
    if interview is None:
        raise NotFoundError("Interview")
    return interview


def search_interviews(
    session: Session, params: InterviewSearchParams
) -> tuple[Sequence[Interview], int]:
    filters = InterviewFilters(
        application_id=params.application_id,
        interview_type=params.interview_type,
        upcoming_from=utc_now() if params.upcoming else None,
    )
    found = repository.search(session, filters, params.sort, params.offset, params.page_size)
    return found, repository.count(session, filters)


def count_all(session: Session) -> int:
    return repository.count(session, InterviewFilters())


def count_upcoming(session: Session) -> int:
    return repository.count(session, InterviewFilters(upcoming_from=utc_now()))


def list_scheduled_within(session: Session, window: timedelta) -> Sequence[Interview]:
    now = utc_now()
    return repository.scheduled_between(session, now, now + window)


def next_scheduled_at(session: Session) -> datetime | None:
    return repository.next_scheduled_at(session, utc_now())


def _check_round_free(
    session: Session, application_id: str, round_number: int, own_id: str | None = None
) -> None:
    existing = repository.get_by_round(session, application_id, round_number)
    if existing is not None and existing.id != own_id:
        raise ConflictError(
            "This application already has an interview for that round.",
            field="body.round",
            detail=f"round {round_number} is taken",
        )


def _record(
    session: Session, interview_id: str, action: str, summary: str, metadata: dict[str, Any]
) -> None:
    # Types, rounds and field names only: feedback and notes may name interviewers.
    audit_service.record_event(
        session,
        f"interview.{action}",
        summary,
        entity_type="interview",
        entity_id=interview_id,
        metadata=metadata,
    )
