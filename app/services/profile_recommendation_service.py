"""Storing recommendations and decisions: shared by the optimizer rules and by skill_service,
which turns a refused verified-skill change into a draft.

It never imports the services that act on decisions (skills, the optimizer), so either can
use it without an import cycle. It does not commit: callers commit their whole change.

One pending recommendation per section (and per skill for verified-skill drafts): a new,
different suggestion supersedes the pending one, and an identical one changes nothing.
"""

from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any

from sqlalchemy.orm import Session

from app.core.exceptions import ConflictError, NotFoundError
from app.models.base import utc_now
from app.models.profile_optimizer import NAUKRI_SECTIONS, ProfileApproval, ProfileRecommendation
from app.repositories import profile_optimizer_repository as repository
from app.services import audit_service
from app.utils.profile_rules import RULES_VERSION

RECOMMENDATION_LIFETIME = timedelta(days=14)


@dataclass(frozen=True)
class Draft:
    section: str
    content: str
    reason: str
    confidence: int
    evidence: list[dict[str, Any]] = field(default_factory=list)
    original_content: str | None = None  # Naukri sections: the last approved content instead
    entity_type: str | None = None
    entity_id: str | None = None
    proposed_changes: dict[str, Any] | None = None
    prompt_version: str = RULES_VERSION  # an LLM-written draft records its prompt instead


@dataclass(frozen=True)
class Proposal:
    recommendation: ProfileRecommendation | None  # None: nothing new to decide
    superseded: int


def propose(session: Session, draft: Draft) -> Proposal:
    pending = repository.pending(session, draft.section, draft.entity_id)
    if any(_same(p, draft) for p in pending):
        return Proposal(None, 0)
    for outdated in pending:
        outdated.status = "superseded"
    original = draft.original_content
    if draft.section in NAUKRI_SECTIONS:
        original = repository.last_approved_content(session, draft.section)
        if original == draft.content:  # already accepted: nothing to change
            return Proposal(None, len(pending))
    recommendation = ProfileRecommendation(
        section=draft.section,
        original_content=original,
        suggested_content=draft.content,
        reason=draft.reason,
        supporting_evidence=draft.evidence,
        confidence=draft.confidence,
        prompt_version=draft.prompt_version,
        entity_type=draft.entity_type,
        entity_id=draft.entity_id,
        proposed_changes=draft.proposed_changes,
        expires_at=utc_now() + RECOMMENDATION_LIFETIME,
    )
    repository.add(session, recommendation)
    return Proposal(recommendation, len(pending))


def pending_for(
    session: Session, section: str, entity_id: str | None = None
) -> ProfileRecommendation:
    """The one pending recommendation for a section (and entity); propose keeps it unique."""
    return repository.pending(session, section, entity_id)[0]


def get(session: Session, recommendation_id: str) -> ProfileRecommendation:
    expire_stale(session)
    recommendation = repository.get(session, recommendation_id)
    if recommendation is None:
        raise NotFoundError("Recommendation")
    return recommendation


def get_pending(session: Session, recommendation_id: str) -> ProfileRecommendation:
    """The recommendation, if a decision can still be made on it."""
    recommendation = get(session, recommendation_id)
    if recommendation.status != "pending":
        raise ConflictError(
            f"This recommendation is {recommendation.status}; only pending ones can be decided.",
            field="status",
            detail=recommendation.status,
        )
    return recommendation


def expire_stale(session: Session) -> int:
    expired = repository.expire_pending(session, utc_now())
    if expired:
        session.expire_all()  # the bulk update bypassed loaded objects
    return expired


def record_decision(
    session: Session,
    recommendation: ProfileRecommendation,
    decision: str,
    edited_content: str | None = None,
    decided_by: str = "api",
) -> None:
    session.add(
        ProfileApproval(
            recommendation=recommendation,
            decision=decision,
            edited_content=edited_content,
            decided_by=decided_by,
        )
    )
    record(session, recommendation, decision)


def record(session: Session, recommendation: ProfileRecommendation, action: str) -> None:
    # The section only: suggestions hold the user's skills and roles.
    audit_service.record_event(
        session,
        f"recommendation.{action}",
        f"Recommendation {action}.",
        entity_type="profile_recommendation",
        entity_id=recommendation.id,
        metadata={"section": recommendation.section},
    )


def _same(pending: ProfileRecommendation, draft: Draft) -> bool:
    return (
        pending.suggested_content == draft.content
        and pending.proposed_changes == draft.proposed_changes
    )
