"""Learning activities and the generated learning roadmap (015b)."""

from typing import Annotated

from fastapi import APIRouter, Path, Query, status

from app.core.database import DbSession
from app.core.dependencies import CurrentUser, LLMProviders
from app.schemas.common import Envelope, error_responses, page_meta, success_response
from app.schemas.learning import (
    AdoptionResponse,
    LearningActivityCreate,
    LearningActivityResponse,
    LearningActivityUpdate,
    LearningSearchParams,
    RoadmapResponse,
)
from app.services import learning_service as service
from app.services import roadmap_service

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


@router.get(
    "/roadmap",
    summary="The current learning roadmap",
    description="The newest generated roadmap. 404 until one is generated.",
    responses=error_responses(401, 404),
)
def get_roadmap(_: CurrentUser, db: DbSession) -> Envelope[RoadmapResponse]:
    return success_response(RoadmapResponse.model_validate(roadmap_service.current(db)))


@router.post(
    "/roadmap/generate",
    summary="Generate a learning roadmap",
    description=(
        "**201**. Skill gaps are computed deterministically: skills the current match scores "
        "of open jobs list as missing, minus skills you have, most demanded first (top 10). "
        "The LLM orders them with your target roles, career goals and approved goal memories "
        "and suggests one activity per item (1-8 items); an item for a skill that is not a "
        "gap is rejected. The new roadmap becomes current. 409 with no gaps (no LLM call); "
        "503 with a `run_id` keeps the previous roadmap."
    ),
    status_code=status.HTTP_201_CREATED,
    responses=error_responses(401, 409, 503),
)
def generate_roadmap(
    _: CurrentUser, db: DbSession, providers: LLMProviders
) -> Envelope[RoadmapResponse]:
    roadmap = roadmap_service.generate(db, providers)
    return success_response(
        RoadmapResponse.model_validate(roadmap), message="Learning roadmap generated."
    )


@router.post(
    "/roadmap/{roadmap_id}/items/{position}/adopt",
    summary="Adopt a roadmap item as a planned learning activity",
    description=(
        "**201**. Creates a `planned` learning activity from item `position` (1-based) of the "
        "current roadmap, linked to your skill of the same name if you have one. 409 if the "
        "roadmap is no longer current or the item was already adopted (`details[0].message` "
        "= its activity id); 404 for an unknown roadmap or position."
    ),
    status_code=status.HTTP_201_CREATED,
    responses=error_responses(401, 404, 409, 422),
)
def adopt_roadmap_item(
    roadmap_id: str,
    position: Annotated[int, Path(ge=1)],
    _: CurrentUser,
    db: DbSession,
) -> Envelope[AdoptionResponse]:
    roadmap, activity = roadmap_service.adopt(db, roadmap_id, position)
    data = AdoptionResponse(
        roadmap=RoadmapResponse.model_validate(roadmap),
        activity=LearningActivityResponse.model_validate(activity),
    )
    return success_response(data, message="Roadmap item adopted.")
