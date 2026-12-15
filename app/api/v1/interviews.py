"""Interviews and their generated preparation material (015c)."""

from typing import Annotated

from fastapi import APIRouter, Query, status

from app.core.database import DbSession
from app.core.dependencies import CurrentUser, LLMProviders
from app.models.interview_preparation import InterviewPreparation
from app.schemas.common import Envelope, error_responses, page_meta, success_response
from app.schemas.interviews import (
    InterviewCreate,
    InterviewResponse,
    InterviewSearchParams,
    InterviewUpdate,
    PreparationResponse,
)
from app.services import interview_prep_service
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


def _preparation(preparation: InterviewPreparation) -> PreparationResponse:
    return PreparationResponse(
        id=preparation.id,
        interview_id=preparation.interview_id,
        agent_run_id=preparation.agent_run_id,
        created_at=preparation.created_at,
        **preparation.content,
    )


@router.post(
    "/{interview_id}/prepare",
    summary="Generate preparation material for the interview",
    description=(
        "**201**. Focus areas, likely questions with answer tips, and questions to ask. Sent "
        "to the LLM: interview type and round, role, company, your skill names and target "
        "roles, and the linked job's title, description (first 4,000 characters, sanitized) "
        "and matched/missing skills. Never your feedback, strengths, weaknesses, next actions "
        "or application notes. A focus area may name only a skill from those facts. Stored; "
        "the newest is current. 503 with a `run_id` keeps the previous preparation."
    ),
    status_code=status.HTTP_201_CREATED,
    responses=error_responses(401, 404, 503),
)
def prepare_interview(
    interview_id: str, _: CurrentUser, db: DbSession, providers: LLMProviders
) -> Envelope[PreparationResponse]:
    preparation = interview_prep_service.prepare(db, providers, interview_id)
    return success_response(_preparation(preparation), message="Preparation generated.")


@router.get(
    "/{interview_id}/preparation",
    summary="The newest preparation for the interview",
    description="404 for an unknown interview or before any preparation was generated.",
    responses=error_responses(401, 404),
)
def get_preparation(
    interview_id: str, _: CurrentUser, db: DbSession
) -> Envelope[PreparationResponse]:
    return success_response(_preparation(interview_prep_service.latest(db, interview_id)))
