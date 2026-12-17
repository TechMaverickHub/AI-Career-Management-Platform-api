"""Skills and verification evidence."""

from typing import Annotated

from fastapi import APIRouter, Query, status

from app.core.database import DbSession
from app.core.dependencies import CurrentUser
from app.schemas.common import Envelope, error_responses, page_meta, success_response
from app.schemas.skills import (
    EvidenceCreate,
    EvidenceResponse,
    SkillCreate,
    SkillResponse,
    SkillSearchParams,
    SkillUpdate,
    VerifiedSkillResponse,
)
from app.services import skill_service as service

router = APIRouter(prefix="/skills", tags=["skills"])


@router.get("", summary="List skills with evidence counts", responses=error_responses(401, 422))
def list_skills(
    _: CurrentUser, db: DbSession, params: Annotated[SkillSearchParams, Query()]
) -> Envelope[list[SkillResponse]]:
    rows, total = service.search_skills(db, params)
    return success_response(
        [SkillResponse.build(skill, count) for skill, count in rows],
        meta=page_meta(params, total),
    )


@router.post(
    "",
    summary="Add a skill",
    status_code=status.HTTP_201_CREATED,
    responses=error_responses(401, 409, 422),
)
def create_skill(body: SkillCreate, _: CurrentUser, db: DbSession) -> Envelope[SkillResponse]:
    skill = service.create_skill(db, body)
    return success_response(SkillResponse.build(skill, 0), message="Skill added.")


@router.patch(
    "/{skill_id}",
    summary="Update a skill",
    description=(
        "Only the fields sent change. On a verified skill, `name` and `proficiency` need an "
        "approval: such a request is refused with 409 `APPROVAL_REQUIRED` and nothing changes."
    ),
    responses=error_responses(401, 404, 409, 422),
)
def update_skill(
    skill_id: str, body: SkillUpdate, _: CurrentUser, db: DbSession
) -> Envelope[SkillResponse]:
    skill = service.update_skill(db, skill_id, body)
    return success_response(
        SkillResponse.build(skill, service.evidence_count(db, skill.id)), message="Skill updated."
    )


@router.post(
    "/{skill_id}/verify",
    summary="Submit verification evidence; marks the skill verified",
    status_code=status.HTTP_201_CREATED,
    responses=error_responses(401, 404, 422),
)
def verify_skill(
    skill_id: str, body: EvidenceCreate, _: CurrentUser, db: DbSession
) -> Envelope[VerifiedSkillResponse]:
    skill = service.verify_skill(db, skill_id, body)
    base = SkillResponse.build(skill, len(skill.evidence))
    evidence = [EvidenceResponse.model_validate(item) for item in skill.evidence]
    return success_response(
        VerifiedSkillResponse(**base.model_dump(), evidence=evidence),
        message="Evidence added; skill verified.",
    )
