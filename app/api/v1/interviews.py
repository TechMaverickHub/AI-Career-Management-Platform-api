"""Interviews. Preparation material arrives with the interview agent (task 015)."""

from typing import Annotated

from fastapi import APIRouter, Query, status

from app.core.database import DbSession
from app.core.dependencies import CurrentUser
from app.schemas.common import Envelope, error_responses, page_meta, success_response
from app.schemas.interviews import (
    InterviewCreate,
    InterviewResponse,
    InterviewSearchParams,
    InterviewUpdate,
)
from app.services import interview_service as service

router = APIRouter(prefix="/interviews", tags=["interviews"])


@router.get(
    "",
    summary="List interviews",
    description="Soonest first by default; unscheduled interviews go last.",
    responses=error_responses(401, 422),
)
def list_interviews(
    _: CurrentUser, db: DbSession, params: Annotated[InterviewSearchParams, Query()]
) -> Envelope[list[InterviewResponse]]:
    interviews, total = service.search_interviews(db, params)
    return success_response(
        [InterviewResponse.model_validate(i) for i in interviews], meta=page_meta(params, total)
    )


@router.post(
    "",
    summary="Add an interview",
    description="The application's status does not change; move it with PATCH /applications.",
    status_code=status.HTTP_201_CREATED,
    responses=error_responses(401, 404, 409, 422),
)
def create_interview(
    body: InterviewCreate, _: CurrentUser, db: DbSession
) -> Envelope[InterviewResponse]:
    interview = service.create_interview(db, body)
    return success_response(InterviewResponse.model_validate(interview), message="Interview added.")


@router.get("/{interview_id}", summary="Interview details", responses=error_responses(401, 404))
def get_interview(interview_id: str, _: CurrentUser, db: DbSession) -> Envelope[InterviewResponse]:
    interview = service.get_interview(db, interview_id)
    return success_response(InterviewResponse.model_validate(interview))


@router.patch(
    "/{interview_id}",
    summary="Update an interview",
    description="Only the fields sent change. `scheduled_at: null` unschedules.",
    responses=error_responses(401, 404, 409, 422),
)
def update_interview(
    interview_id: str, body: InterviewUpdate, _: CurrentUser, db: DbSession
) -> Envelope[InterviewResponse]:
    interview = service.update_interview(db, interview_id, body)
    return success_response(
        InterviewResponse.model_validate(interview), message="Interview updated."
    )
