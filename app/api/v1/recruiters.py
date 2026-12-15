"""Recruiters and interaction history. Private: nothing here leaves the machine or messages
anyone."""

from typing import Annotated

from fastapi import APIRouter, Query, status

from app.core.database import DbSession
from app.core.dependencies import CurrentUser
from app.schemas.common import Envelope, Pagination, error_responses, page_meta, success_response
from app.schemas.recruiters import (
    InteractionCreate,
    InteractionResponse,
    RecruiterCreate,
    RecruiterResponse,
    RecruiterSearchParams,
    RecruiterUpdate,
)
from app.services import recruiter_service as service

router = APIRouter(prefix="/recruiters", tags=["recruiters"])


@router.get("", summary="List recruiters", responses=error_responses(401, 422))
def list_recruiters(
    _: CurrentUser, db: DbSession, params: Annotated[RecruiterSearchParams, Query()]
) -> Envelope[list[RecruiterResponse]]:
    recruiters, total = service.search_recruiters(db, params)
    return success_response(
        [RecruiterResponse.model_validate(r) for r in recruiters], meta=page_meta(params, total)
    )


@router.post(
    "",
    summary="Add a recruiter; contact details stay local",
    status_code=status.HTTP_201_CREATED,
    responses=error_responses(401, 422),
)
def create_recruiter(
    body: RecruiterCreate, _: CurrentUser, db: DbSession
) -> Envelope[RecruiterResponse]:
    recruiter = service.create_recruiter(db, body)
    return success_response(RecruiterResponse.model_validate(recruiter), message="Recruiter added.")


@router.patch(
    "/{recruiter_id}",
    summary="Update a recruiter",
    description="Only the fields sent change; null clears an optional field.",
    responses=error_responses(401, 404, 422),
)
def update_recruiter(
    recruiter_id: str, body: RecruiterUpdate, _: CurrentUser, db: DbSession
) -> Envelope[RecruiterResponse]:
    recruiter = service.update_recruiter(db, recruiter_id, body)
    return success_response(
        RecruiterResponse.model_validate(recruiter), message="Recruiter updated."
    )


@router.post(
    "/{recruiter_id}/interactions",
    summary="Log an interaction that happened",
    status_code=status.HTTP_201_CREATED,
    responses=error_responses(401, 404, 422),
)
def add_interaction(
    recruiter_id: str, body: InteractionCreate, _: CurrentUser, db: DbSession
) -> Envelope[InteractionResponse]:
    interaction = service.add_interaction(db, recruiter_id, body)
    return success_response(
        InteractionResponse.model_validate(interaction), message="Interaction logged."
    )


@router.get(
    "/{recruiter_id}/interactions",
    summary="Interaction history, newest first",
    responses=error_responses(401, 404, 422),
)
def list_interactions(
    recruiter_id: str, _: CurrentUser, db: DbSession, page: Pagination
) -> Envelope[list[InteractionResponse]]:
    items, total = service.list_interactions(db, recruiter_id, page.offset, page.page_size)
    return success_response(
        [InteractionResponse.model_validate(i) for i in items], meta=page_meta(page, total)
    )


INTERACTION_ACTIONS = "/{recruiter_id}/interactions/{interaction_id}/actions"


@router.post(
    f"{INTERACTION_ACTIONS}/confirm",
    summary="Confirm the actions found in an interaction",
    description=(
        "Actions (send resume, schedule a call, share details, apply, follow up) are found by "
        "local rules when an interaction is logged, never by an LLM. Confirming marks them "
        "`confirmed` and, if the interaction has no follow-up date, sets it to the earliest "
        "due date. Nothing contacts the recruiter. 409 unless `pending`; 404."
    ),
    responses=error_responses(401, 404, 409),
)
def confirm_actions(
    recruiter_id: str, interaction_id: str, _: CurrentUser, db: DbSession
) -> Envelope[InteractionResponse]:
    interaction = service.decide_actions(db, recruiter_id, interaction_id, "confirmed")
    return success_response(
        InteractionResponse.model_validate(interaction), message="Actions confirmed."
    )


@router.post(
    f"{INTERACTION_ACTIONS}/dismiss",
    summary="Dismiss the actions found in an interaction",
    description="Marks them `dismissed`; nothing else changes. 409 unless `pending`; 404.",
    responses=error_responses(401, 404, 409),
)
def dismiss_actions(
    recruiter_id: str, interaction_id: str, _: CurrentUser, db: DbSession
) -> Envelope[InteractionResponse]:
    interaction = service.decide_actions(db, recruiter_id, interaction_id, "dismissed")
    return success_response(
        InteractionResponse.model_validate(interaction), message="Actions dismissed."
    )
