"""Skills, their evidence, and the protection of verified skills.

A verified skill is backed by evidence the user supplied, and later features rely on it. Its
material facts (MATERIAL_FIELDS) can't change in one call. Such a request is refused with
APPROVAL_REQUIRED, audited, and turned into a pending `verified_skill` recommendation. Approving
that recommendation (profile optimizer) applies the change through apply_approved_change.
"""

from collections.abc import Sequence
from typing import Any

from sqlalchemy.orm import Session

from app.core.exceptions import ApprovalRequiredError, ConflictError, NotFoundError
from app.models.base import utc_now
from app.models.profile_optimizer import ProfileRecommendation
from app.models.skill import VERIFICATION_STATUSES, Skill, SkillEvidence
from app.repositories import skills_repository as repository
from app.repositories.skills_repository import SkillFilters
from app.schemas.skills import EvidenceCreate, SkillCreate, SkillSearchParams, SkillUpdate
from app.services import audit_service, profile_recommendation_service
from app.services.profile_recommendation_service import Draft
from app.utils.deduplication import normalise_text

MATERIAL_FIELDS = ("name", "proficiency")


def create_skill(session: Session, data: SkillCreate) -> Skill:
    name_key = _free_name_key(session, data.name)
    skill = Skill(
        name=data.name,
        name_key=name_key,
        category=data.category,
        proficiency=data.proficiency,
        last_assessed_at=utc_now() if data.proficiency else None,
    )
    repository.add(session, skill)
    _record(session, skill.id, "created", "Skill added.", {})
    session.commit()
    return skill


def update_skill(session: Session, skill_id: str, data: SkillUpdate) -> Skill:
    skill = get_skill(session, skill_id)
    # Only real changes count: re-sending the current value is not a change.
    changes = {
        field: value
        for field, value in data.model_dump(exclude_unset=True).items()
        if getattr(skill, field) != value
    }
    _refuse_material_change_if_verified(session, skill, changes)

    if "name" in changes:
        skill.name_key = _free_name_key(session, changes["name"], skill.id)
    if "proficiency" in changes:
        skill.last_assessed_at = utc_now()
    for field, value in changes.items():
        setattr(skill, field, value)
    if changes:
        _record(session, skill.id, "updated", "Skill updated.", {"fields": sorted(changes)})
    session.commit()
    return skill


def apply_approved_change(session: Session, skill_id: str, changes: dict[str, Any]) -> Skill:
    """Apply a verified-skill change the user approved. Does not commit: the approval and the
    change are one transaction. The name is checked again: another skill may have taken it."""
    skill = get_skill(session, skill_id)
    if "name" in changes:
        skill.name_key = _free_name_key(session, changes["name"], skill.id)
    if "proficiency" in changes:
        skill.last_assessed_at = utc_now()
    for field, value in changes.items():
        setattr(skill, field, value)
    _record(
        session,
        skill.id,
        "change_approved",
        "Approved skill change applied.",
        {"fields": sorted(changes)},
    )
    return skill


def verify_skill(session: Session, skill_id: str, data: EvidenceCreate) -> Skill:
    """Record evidence and mark the skill verified. More evidence on a verified skill only
    strengthens it, so it is allowed."""
    skill = get_skill(session, skill_id)
    now = utc_now()
    evidence = SkillEvidence(
        skill=skill,
        source_type=data.source_type,
        source_reference=data.source_reference,
        evidence_description=data.evidence_description,
        verified_at=now,
    )
    repository.add(session, evidence)
    skill.verification_status = "verified"
    skill.last_assessed_at = now
    metadata = {"source_type": data.source_type}
    _record(session, skill.id, "verified", "Skill evidence added; skill verified.", metadata)
    session.commit()
    return skill


def get_skill(session: Session, skill_id: str) -> Skill:
    skill = repository.get(session, skill_id)
    if skill is None:
        raise NotFoundError("Skill")
    return skill


def all_skills(session: Session) -> Sequence[Skill]:
    return repository.all_skills(session)


def all_names(session: Session) -> Sequence[str]:
    return repository.all_names(session)


def evidence_count(session: Session, skill_id: str) -> int:
    return repository.count_evidence(session, skill_id)


def search_skills(
    session: Session, params: SkillSearchParams
) -> tuple[Sequence[tuple[Skill, int]], int]:
    filters = SkillFilters(
        q=params.q, category=params.category, verification_status=params.verification_status
    )
    rows = repository.search(session, filters, params.sort, params.offset, params.page_size)
    return rows, repository.count(session, filters)


def count_by_status(session: Session) -> dict[str, int]:
    counts = repository.count_by_status(session)
    return {status: counts.get(status, 0) for status in VERIFICATION_STATUSES}


def _refuse_material_change_if_verified(
    session: Session, skill: Skill, changes: dict[str, Any]
) -> None:
    blocked = sorted(field for field in changes if field in MATERIAL_FIELDS)
    if skill.verification_status != "verified" or not blocked:
        return
    # Audit the attempt even though nothing changes: refused sensitive changes matter.
    _record(
        session,
        skill.id,
        "change_blocked",
        "Change to a verified skill refused.",
        {"fields": blocked},
    )
    draft = _approval_draft(session, skill, {field: changes[field] for field in blocked})
    session.commit()
    raise ApprovalRequiredError(
        "Changing a verified skill needs approval. An approval draft was created.",
        field=f"body.{blocked[0]}",
        detail=f"verified skill: {', '.join(blocked)} cannot change without an approval",
        recommendation_id=draft.id,
    )


def _approval_draft(
    session: Session, skill: Skill, proposed: dict[str, Any]
) -> ProfileRecommendation:
    """The pending recommendation for this change: an identical pending one is reused, and a
    different one is superseded."""

    def describe(values: dict[str, Any]) -> str:
        return "; ".join(f"{field}: {values[field] or '-'}" for field in sorted(values))

    draft = Draft(
        section="verified_skill",
        content=describe(proposed),
        original_content=describe({field: getattr(skill, field) for field in proposed}),
        reason="You asked to change a verified skill; it changes once you approve.",
        confidence=100,
        evidence=[{"skill_id": skill.id, "fields": sorted(proposed)}],
        entity_type="skill",
        entity_id=skill.id,
        proposed_changes=proposed,
    )
    proposal = profile_recommendation_service.propose(session, draft)
    if proposal.recommendation is None:  # the same change is already waiting
        return profile_recommendation_service.pending_for(session, "verified_skill", skill.id)
    profile_recommendation_service.record(session, proposal.recommendation, "created")
    return proposal.recommendation


def _free_name_key(session: Session, name: str, own_id: str | None = None) -> str:
    """The name's key, if no other skill has it."""
    key = normalise_text(name)
    existing = repository.get_by_key(session, key)
    if existing is not None and existing.id != own_id:
        raise ConflictError("A skill with this name already exists.")
    return key


def _record(
    session: Session, skill_id: str, action: str, summary: str, metadata: dict[str, Any]
) -> None:
    audit_service.record_event(
        session,
        f"skill.{action}",
        summary,
        entity_type="skill",
        entity_id=skill_id,
        metadata=metadata,
    )
