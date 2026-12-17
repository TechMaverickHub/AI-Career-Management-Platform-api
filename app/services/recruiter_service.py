"""Recruiters and their interaction history.

Private data. Audit events carry only ids, field names, the interaction type and action
types: never a name, email, phone number, note, message or action evidence. Actions in a
message are found by local rules (app/utils/recruiter_actions.py), never by an LLM: the
message is a private conversation. The user confirms or dismisses them; nothing here ever
contacts a recruiter.
"""

from collections.abc import Sequence
from datetime import date, timedelta
from typing import Any

from sqlalchemy.orm import Session

from app.core.exceptions import ConflictError, FieldValidationError, NotFoundError
from app.models.base import utc_now
from app.models.company import Company
from app.models.recruiter import Recruiter, RecruiterInteraction
from app.repositories import recruiters_repository as repository
from app.repositories.recruiters_repository import RecruiterFilters
from app.schemas.recruiters import (
    InteractionCreate,
    RecruiterCreate,
    RecruiterSearchParams,
    RecruiterUpdate,
)
from app.services import audit_service, company_service
from app.utils import recruiter_actions

# Interactions record what happened; this tolerates a client clock slightly ahead of ours.
CLOCK_SKEW = timedelta(minutes=5)


def create_recruiter(session: Session, data: RecruiterCreate) -> Recruiter:
    recruiter = Recruiter(
        name=data.name,
        company=_company(session, data.company_name),
        email=data.email,
        phone=data.phone,
        notes=data.notes,
    )
    repository.add(session, recruiter)
    _record(session, recruiter.id, "created", "Recruiter added.", {})
    session.commit()
    return recruiter


def update_recruiter(session: Session, recruiter_id: str, data: RecruiterUpdate) -> Recruiter:
    recruiter = get_recruiter(session, recruiter_id)
    changes = data.model_dump(exclude_unset=True)
    if "company_name" in changes:
        recruiter.company = _company(session, changes.pop("company_name"))
    for field, value in changes.items():
        setattr(recruiter, field, value)
    if data.model_fields_set:
        fields = {"fields": sorted(data.model_fields_set)}
        _record(session, recruiter.id, "updated", "Recruiter details updated.", fields)
    session.commit()
    return recruiter


def get_recruiter(session: Session, recruiter_id: str) -> Recruiter:
    recruiter = repository.get(session, recruiter_id)
    if recruiter is None:
        raise NotFoundError("Recruiter")
    return recruiter


def search_recruiters(
    session: Session, params: RecruiterSearchParams
) -> tuple[Sequence[Recruiter], int]:
    filters = RecruiterFilters(q=params.q, company=params.company)
    found = repository.search(session, filters, params.sort, params.offset, params.page_size)
    return found, repository.count(session, filters)


def add_interaction(
    session: Session, recruiter_id: str, data: InteractionCreate
) -> RecruiterInteraction:
    recruiter = get_recruiter(session, recruiter_id)
    now = utc_now()
    happened_at = data.interaction_date or now
    if happened_at > now + CLOCK_SKEW:
        raise FieldValidationError("body.interaction_date", "must not be in the future")

    interaction = RecruiterInteraction(
        recruiter=recruiter,
        interaction_type=data.interaction_type,
        message=data.message,
        interaction_date=happened_at,
        next_follow_up=data.next_follow_up,
    )
    _extract_actions(session, recruiter.id, interaction)
    repository.add(session, interaction)
    # Back-filled history must not make the recruiter look less recently contacted.
    if recruiter.last_contacted_at is None or happened_at > recruiter.last_contacted_at:
        recruiter.last_contacted_at = happened_at
    metadata = {"interaction_type": data.interaction_type}
    _record(session, recruiter.id, "interaction_added", "Recruiter interaction logged.", metadata)
    session.commit()
    return interaction


def decide_actions(
    session: Session, recruiter_id: str, interaction_id: str, decision: str
) -> RecruiterInteraction:
    """`confirmed` or `dismissed`. Confirming sets the follow-up date to the earliest due
    date, unless the interaction already has one."""
    interaction = repository.get_interaction(session, recruiter_id, interaction_id)
    if interaction is None:
        raise NotFoundError("Interaction")
    if interaction.confirmation_status != "pending":
        raise ConflictError(
            f"No actions are waiting for a decision ({interaction.confirmation_status}).",
            field="confirmation_status",
            detail=interaction.confirmation_status,
        )
    interaction.confirmation_status = decision
    due = sorted(a["due_date"] for a in interaction.extracted_actions if a["due_date"])
    if decision == "confirmed" and due and interaction.next_follow_up is None:
        interaction.next_follow_up = date.fromisoformat(due[0])
    metadata = {"interaction_id": interaction.id}
    _record(
        session, recruiter_id, f"actions_{decision}", f"Interaction actions {decision}.", metadata
    )
    session.commit()
    return interaction


def list_interactions(
    session: Session, recruiter_id: str, offset: int, limit: int
) -> tuple[Sequence[RecruiterInteraction], int]:
    get_recruiter(session, recruiter_id)  # 404 for an unknown recruiter, not an empty list
    items = repository.list_interactions(session, recruiter_id, offset, limit)
    return items, repository.count_interactions(session, recruiter_id)


def _extract_actions(
    session: Session, recruiter_id: str, interaction: RecruiterInteraction
) -> None:
    actions = recruiter_actions.extract(interaction.message, interaction.interaction_date.date())
    interaction.extracted_actions = actions
    interaction.confirmation_status = "pending" if actions else "none"
    if actions:
        metadata = {"count": len(actions), "types": [a["type"] for a in actions]}
        _record(session, recruiter_id, "actions_extracted", "Interaction actions found.", metadata)


def _company(session: Session, name: str | None) -> Company | None:
    """The shared company record for this name; None unlinks."""
    return company_service.find_or_create(session, name) if name else None


def _record(
    session: Session, recruiter_id: str, action: str, summary: str, metadata: dict[str, Any]
) -> None:
    audit_service.record_event(
        session,
        f"recruiter.{action}",
        summary,
        entity_type="recruiter",
        entity_id=recruiter_id,
        metadata=metadata,
    )
