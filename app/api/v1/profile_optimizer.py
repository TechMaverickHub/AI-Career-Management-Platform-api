"""Profile optimizer: evidence-only recommendations and the user's decisions on them.

Nothing here touches Naukri: an approved Naukri-section change only joins the update queue.
"""

from typing import Annotated

from fastapi import APIRouter, Query

from app.core.database import DbSession
from app.core.dependencies import CurrentUser
from app.schemas.common import Envelope, error_responses, page_meta, success_response
from app.schemas.profile_optimizer import (
    EditInput,
    EvaluationResponse,
    RecommendationDetail,
    RecommendationResponse,
    RecommendationSearchParams,
)
from app.services import profile_optimizer_service as service

router = APIRouter(prefix="/profile-optimizer", tags=["profile-optimizer"])
RECOMMENDATION = "/recommendations/{recommendation_id}"


@router.post(
    "/evaluate",
    summary="Evaluate the profile and create recommendations",
    description=(
        "Evidence-only rules (`rules-1.0`): key skills and a headline built from your own "
        "skills, verification and target roles. An identical pending suggestion is kept; a "
        "different one supersedes it. Empty profile fields are listed, not recommended."
    ),
    responses=error_responses(401),
)
def evaluate(_: CurrentUser, db: DbSession) -> Envelope[EvaluationResponse]:
    result = service.evaluate(db)
    body = EvaluationResponse(
        created=[RecommendationResponse.model_validate(r) for r in result.created],
        superseded=result.superseded,
        unchanged=result.unchanged,
        missing_profile_fields=result.missing_profile_fields,
    )
    return success_response(body, message="Profile evaluated.")


@router.get(
    "/recommendations",
    summary="List recommendations",
    description="Newest first. Pending ones past `expires_at` are shown as `expired`.",
    responses=error_responses(401, 422),
)
def list_recommendations(
    _: CurrentUser, db: DbSession, params: Annotated[RecommendationSearchParams, Query()]
) -> Envelope[list[RecommendationResponse]]:
    found, total = service.search_recommendations(db, params)
    return success_response(
        [RecommendationResponse.model_validate(r) for r in found], meta=page_meta(params, total)
    )


@router.get(
    RECOMMENDATION,
    summary="Recommendation details",
    description="With evidence, confidence, every decision, and the queued update if any.",
    responses=error_responses(401, 404),
)
def get_recommendation(
    recommendation_id: str, _: CurrentUser, db: DbSession
) -> Envelope[RecommendationDetail]:
    recommendation = service.get_recommendation(db, recommendation_id)
    return success_response(RecommendationDetail.model_validate(recommendation))


@router.post(
    f"{RECOMMENDATION}/approve",
    summary="Approve",
    description=(
        "Key skills and headline: queues a Naukri update (one queued per day; later ones "
        "wait as `approved`). Verified-skill drafts: applies the change to the skill. Only "
        "pending recommendations can be decided (409 otherwise)."
    ),
    responses=error_responses(401, 404, 409),
)
def approve(
    recommendation_id: str, _: CurrentUser, db: DbSession
) -> Envelope[RecommendationDetail]:
    recommendation = service.approve(db, recommendation_id)
    return success_response(
        RecommendationDetail.model_validate(recommendation), message="Recommendation approved."
    )


@router.post(
    f"{RECOMMENDATION}/reject",
    summary="Reject",
    responses=error_responses(401, 404, 409),
)
def reject(recommendation_id: str, _: CurrentUser, db: DbSession) -> Envelope[RecommendationDetail]:
    recommendation = service.reject(db, recommendation_id)
    return success_response(
        RecommendationDetail.model_validate(recommendation), message="Recommendation rejected."
    )


@router.post(
    f"{RECOMMENDATION}/edit",
    summary="Edit the suggestion",
    description=(
        "Replaces the suggested content; the recommendation stays pending and needs approval. "
        "Verified-skill drafts can't be edited (409)."
    ),
    responses=error_responses(401, 404, 409, 422),
)
def edit(
    recommendation_id: str, body: EditInput, _: CurrentUser, db: DbSession
) -> Envelope[RecommendationDetail]:
    recommendation = service.edit(db, recommendation_id, body.suggested_content)
    return success_response(
        RecommendationDetail.model_validate(recommendation), message="Suggestion edited."
    )
