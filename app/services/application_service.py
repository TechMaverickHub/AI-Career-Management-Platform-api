"""Recording and tracking applications. Nothing here submits anything anywhere.

The status lifecycle is STATUS_TRANSITIONS (models/application.py). A linked job becomes
"applied" once the application has been sent (any status but planned or withdrawn).
"""

from collections.abc import Sequence
from datetime import date
from typing import Any

from sqlalchemy.orm import Session

from app.core.exceptions import ConflictError, FieldValidationError, NotFoundError
from app.models.application import (
    APPLICATION_STATUSES,
    OPEN_STATUSES,
    STATUS_TRANSITIONS,
    Application,
)
from app.models.company import Company
from app.models.job import Job
from app.repositories import applications_repository as repository
from app.repositories.applications_repository import ApplicationFilters
from app.schemas.applications import (
    ApplicationCreate,
    ApplicationSearchParams,
    ApplicationUpdate,
)
from app.services import audit_service, company_service, job_service

# Statuses that mean the application was sent. "withdrawn" may come before sending.
SENT_STATUSES = frozenset(APPLICATION_STATUSES) - {"planned", "withdrawn"}


def today() -> date:
    # The API runs on the user's own machine, so the local date is the user's date.
    return date.today()


def create_application(session: Session, data: ApplicationCreate) -> Application:
    _check_not_future(data.application_date)
    company, role, job = _company_role_job(session, data)
    application = Application(
        job=job,
        company=company,
        role=role,
        status=data.status,
        application_date=_default_date(data.status, data.application_date),
        next_follow_up=data.next_follow_up,
        resume_version=data.resume_version,
        notes=data.notes,
    )
    repository.add(session, application)
    _sync_job(application)
    _record(session, application, "created", "Application recorded.", {"status": data.status})
    session.commit()
    return application


def _company_role_job(session: Session, data: ApplicationCreate) -> tuple[Company, str, Job | None]:
    if data.job_id is None:
        # ApplicationCreate guarantees company_name and role when there is no job.
        if data.company_name is None or data.role is None:
            raise FieldValidationError("body", "company_name and role are required")
        return company_service.find_or_create(session, data.company_name), data.role, None
    job = job_service.get_job(session, data.job_id)
    if repository.get_by_job(session, job.id) is not None:
        raise ConflictError("This job already has an application; update that one instead.")
    return job.company, data.role or job.title, job


def get_application(session: Session, application_id: str) -> Application:
    application = repository.get(session, application_id)
    if application is None:
        raise NotFoundError("Application")
    return application


def update_application(
    session: Session, application_id: str, data: ApplicationUpdate
) -> Application:
    application = get_application(session, application_id)
    changes = data.model_dump(exclude_unset=True)
    old_status = application.status
    new_status = changes.pop("status", old_status)
    check_transition(old_status, new_status)
    _check_not_future(changes.get("application_date"))

    for field, value in changes.items():
        setattr(application, field, value)
    if new_status != old_status:
        application.status = new_status
        application.application_date = _default_date(new_status, application.application_date)
        metadata = {"from": old_status, "to": new_status}
        _record(session, application, "status_changed", "Application status changed.", metadata)
    if changes:
        fields = {"fields": sorted(changes)}
        _record(session, application, "updated", "Application details updated.", fields)
    _sync_job(application)
    session.commit()
    return application


def delete_application(session: Session, application_id: str) -> None:
    application = get_application(session, application_id)
    if application.job is not None:
        job_service.unmark_applied(application.job)
    _record(session, application, "deleted", "Application deleted.", {})
    repository.delete(session, application)
    session.commit()


def search_applications(
    session: Session, params: ApplicationSearchParams
) -> tuple[Sequence[Application], int]:
    filters = ApplicationFilters(
        status=params.status,
        company=params.company,
        follow_up_by=today() if params.follow_up_due else None,
        open_statuses=OPEN_STATUSES,
    )
    found = repository.search(session, filters, params.sort, params.offset, params.page_size)
    return found, repository.count(session, filters)


def count_by_status(session: Session) -> dict[str, int]:
    counts = repository.count_by_status(session)
    return {status: counts.get(status, 0) for status in APPLICATION_STATUSES}


def count_follow_ups_due(session: Session) -> int:
    return repository.count(session, _follow_ups_due())


def list_follow_ups_due(session: Session) -> Sequence[Application]:
    return repository.find_all(session, _follow_ups_due())


def _follow_ups_due() -> ApplicationFilters:
    # Open applications whose follow-up date is today or earlier.
    return ApplicationFilters(follow_up_by=today(), open_statuses=OPEN_STATUSES)


def check_transition(current: str, target: str) -> None:
    if target == current or target in STATUS_TRANSITIONS[current]:
        return
    allowed = ", ".join(STATUS_TRANSITIONS[current]) or "none (final status)"
    raise ConflictError(
        "Status change not allowed.",
        field="body.status",
        detail=f"cannot move from {current} to {target}; allowed: {allowed}",
    )


def _check_not_future(value: date | None) -> None:
    if value is not None and value > today():
        raise FieldValidationError("body.application_date", "must not be in the future")


def _default_date(status: str, given: date | None) -> date | None:
    """A sent application has a date; today if the user didn't give one."""
    if given is None and status in SENT_STATUSES:
        return today()
    return given


def _sync_job(application: Application) -> None:
    if application.job is not None and application.status in SENT_STATUSES:
        job_service.mark_applied(application.job)


def _record(
    session: Session,
    application: Application,
    action: str,
    summary: str,
    metadata: dict[str, Any],
) -> None:
    # Fixed summaries and field names only: role and notes are the user's text.
    audit_service.record_event(
        session,
        f"application.{action}",
        summary,
        entity_type="application",
        entity_id=application.id,
        metadata=metadata,
    )
