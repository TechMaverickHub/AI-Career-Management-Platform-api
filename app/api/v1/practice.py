"""Answer practice on bank questions, and its trend."""

from typing import Annotated

from fastapi import APIRouter, Query, status

from app.core.database import DbSession
from app.core.dependencies import CurrentUser, LLMProviders
from app.schemas.common import Envelope, PageParams, error_responses, page_meta, success_response
from app.schemas.practice import (
    AttemptCreate,
    AttemptCreated,
    AttemptRating,
    AttemptResponse,
    ProgressParams,
    WeekProgress,
)
from app.services import practice_service as service

router = APIRouter(tags=["practice"])


@router.post(
    "/questions/{question_id}/attempts",
    summary="Answer a question from memory and get feedback",
    description=(
        "The answer is saved first. If no provider can reply, still 201, with `feedback: null` "
        "and `feedback_error`. The text is sanitized before it is sent. To answer the "
        "follow-up, send `follow_up_to` with that attempt's id (409 if it has no feedback)."
    ),
    status_code=status.HTTP_201_CREATED,
    responses=error_responses(401, 404, 409, 422),
)
def create_attempt(
    question_id: str,
    body: AttemptCreate,
    _: CurrentUser,
    db: DbSession,
    providers: LLMProviders,
) -> Envelope[AttemptCreated]:
    attempt, error = service.create_attempt(db, providers, question_id, body)
    data = AttemptCreated.model_validate(attempt)
    data.feedback_error = error
    return success_response(data, message="Answer saved.")


@router.get(
    "/questions/{question_id}/attempts",
    summary="Past attempts, newest first",
    responses=error_responses(401, 404, 422),
)
def list_attempts(
    question_id: str,
    _: CurrentUser,
    db: DbSession,
    params: Annotated[PageParams, Query()],
) -> Envelope[list[AttemptResponse]]:
    attempts, total = service.list_attempts(db, question_id, params)
    return success_response(
        [AttemptResponse.model_validate(a) for a in attempts], meta=page_meta(params, total)
    )


@router.patch(
    "/questions/{question_id}/attempts/{attempt_id}",
    summary="Rate your own attempt, 1 to 5",
    responses=error_responses(401, 404, 422),
)
def rate_attempt(
    question_id: str, attempt_id: str, body: AttemptRating, _: CurrentUser, db: DbSession
) -> Envelope[AttemptResponse]:
    attempt = service.rate_attempt(db, question_id, attempt_id, body.rating)
    return success_response(AttemptResponse.model_validate(attempt), message="Rating saved.")


@router.get(
    "/practice/progress",
    summary="Attempts and average rating per week",
    responses=error_responses(401, 422),
)
def progress(
    _: CurrentUser, db: DbSession, params: Annotated[ProgressParams, Query()]
) -> Envelope[list[WeekProgress]]:
    return success_response(service.progress(db, params))
