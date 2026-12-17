"""Learning activities and their progress.

Status moves freely (learning is not a pipeline), but completed_at always matches it: it is
set on entering "completed" and cleared on leaving it.
"""

from collections.abc import Sequence
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy.orm import Session

from app.core.exceptions import FieldValidationError, NotFoundError
from app.models.base import utc_now
from app.models.learning import LEARNING_STATUSES, LearningActivity
from app.models.skill import Skill
from app.repositories import learning_repository as repository
from app.repositories.learning_repository import LearningFilters
from app.schemas.learning import (
    LearningActivityCreate,
    LearningActivityUpdate,
    LearningSearchParams,
)
from app.services import audit_service, skill_service

# Completion records what happened; this tolerates a client clock slightly ahead of ours.
CLOCK_SKEW = timedelta(minutes=5)
COMPLETED = "completed"


def create_activity(session: Session, data: LearningActivityCreate) -> LearningActivity:
    activity = add_activity(session, data)
    session.commit()
    return activity


def add_activity(session: Session, data: LearningActivityCreate) -> LearningActivity:
    """Adds and audits without committing, for callers that change more in one transaction."""
    activity = LearningActivity(
        activity=data.activity,
        skill=_skill(session, data.skill_id),
        status=data.status,
        hours_spent=data.hours_spent,
        evidence=data.evidence,
        completed_at=_completed_at(data.status, data.completed_at),
    )
    repository.add(session, activity)
    _record(session, activity.id, "activity_added", "Learning activity added.", {})
    return activity


def update_activity(
    session: Session, activity_id: str, data: LearningActivityUpdate
) -> LearningActivity:
    activity = get_activity(session, activity_id)
    changes = data.model_dump(exclude_unset=True)
    old_status = activity.status
    new_status = changes.pop("status", old_status)
    given_completed_at = changes.pop("completed_at", None)
    if given_completed_at is not None and new_status != COMPLETED:
        raise FieldValidationError("body.completed_at", "only allowed with status completed")

    if "skill_id" in changes:
        activity.skill = _skill(session, changes.pop("skill_id"))
    for field, value in changes.items():
        setattr(activity, field, value)
    _apply_status(activity, new_status, given_completed_at)

    if new_status != old_status:
        metadata = {"from": old_status, "to": new_status}
        _record(session, activity.id, "status_changed", "Learning status changed.", metadata)
    if data.model_fields_set - {"status"}:
        fields = {"fields": sorted(data.model_fields_set - {"status"})}
        _record(session, activity.id, "activity_updated", "Learning activity updated.", fields)
    session.commit()
    return activity


def get_activity(session: Session, activity_id: str) -> LearningActivity:
    activity = repository.get(session, activity_id)
    if activity is None:
        raise NotFoundError("Learning activity")
    return activity


def search_activities(
    session: Session, params: LearningSearchParams
) -> tuple[Sequence[LearningActivity], int]:
    filters = LearningFilters(status=params.status, skill_id=params.skill_id)
    found = repository.search(session, filters, params.sort, params.offset, params.page_size)
    return found, repository.count(session, filters)


def count_by_status(session: Session) -> dict[str, int]:
    counts = repository.count_by_status(session)
    return {status: counts.get(status, 0) for status in LEARNING_STATUSES}


def total_hours(session: Session) -> float:
    return repository.total_hours(session)


def _apply_status(
    activity: LearningActivity, new_status: str, given_completed_at: datetime | None
) -> None:
    """Keep completed_at in step with the status."""
    if new_status != COMPLETED:
        activity.completed_at = None
    elif given_completed_at is not None or activity.status != COMPLETED:
        activity.completed_at = _completed_at(new_status, given_completed_at)
    activity.status = new_status


def _completed_at(status: str, given: datetime | None) -> datetime | None:
    if status != COMPLETED:
        return None
    now = utc_now()
    if given is not None and given > now + CLOCK_SKEW:
        raise FieldValidationError("body.completed_at", "must not be in the future")
    return given or now


def _skill(session: Session, skill_id: str | None) -> Skill | None:
    return skill_service.get_skill(session, skill_id) if skill_id else None


def _record(
    session: Session, activity_id: str, action: str, summary: str, metadata: dict[str, Any]
) -> None:
    # Field names and statuses only: titles and evidence are the user's text.
    audit_service.record_event(
        session,
        f"learning.{action}",
        summary,
        entity_type="learning_activity",
        entity_id=activity_id,
        metadata=metadata,
    )
