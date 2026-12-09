"""Learning activities. The roadmap endpoints arrive with roadmap generation (task 015)."""

from typing import Annotated

from fastapi import APIRouter, Query, status

from app.core.database import DbSession
from app.core.dependencies import CurrentUser
from app.schemas.common import Envelope, error_responses, page_meta, success_response
from app.schemas.learning import (
    LearningActivityCreate,
    LearningActivityResponse,
    LearningActivityUpdate,
    LearningSearchParams,
)
from app.services import learning_service as service

router = APIRouter(prefix="/learning", tags=["learning"])


@router.get("/activities", summary="List learning activities", responses=error_responses(401, 422))
def list_activities(
    _: CurrentUser, db: DbSession, params: Annotated[LearningSearchParams, Query()]
) -> Envelope[list[LearningActivityResponse]]:
    activities, total = service.search_activities(db, params)
    return success_response(
        [LearningActivityResponse.model_validate(a) for a in activities],
        meta=page_meta(params, total),
    )


@router.post(
    "/activities",
    summary="Add a learning activity",
    status_code=status.HTTP_201_CREATED,
    responses=error_responses(401, 404, 422),
)
def create_activity(
    body: LearningActivityCreate, _: CurrentUser, db: DbSession
) -> Envelope[LearningActivityResponse]:
    activity = service.create_activity(db, body)
    return success_response(
        LearningActivityResponse.model_validate(activity), message="Learning activity added."
    )


@router.patch(
    "/activities/{activity_id}",
    summary="Update progress",
    description=(
        "Only the fields sent change. `hours_spent` is the new total. `completed_at` is set on "
        "entering `completed` (now, unless given) and cleared on leaving it."
    ),
    responses=error_responses(401, 404, 422),
)
def update_activity(
    activity_id: str, body: LearningActivityUpdate, _: CurrentUser, db: DbSession
) -> Envelope[LearningActivityResponse]:
    activity = service.update_activity(db, activity_id, body)
    return success_response(
        LearningActivityResponse.model_validate(activity), message="Learning activity updated."
    )
