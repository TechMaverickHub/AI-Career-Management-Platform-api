"""The question bank and its revision."""

from typing import Annotated

from fastapi import APIRouter, Query, status

from app.core.database import DbSession
from app.core.dependencies import CurrentUser
from app.schemas.common import Envelope, error_responses, page_meta, success_response
from app.schemas.questions import (
    QuestionCreate,
    QuestionResponse,
    QuestionSearchParams,
    QuestionUpdate,
    ReviewRequest,
)
from app.services import question_service as service

router = APIRouter(prefix="/questions", tags=["questions"])


@router.get(
    "",
    summary="List questions",
    description="`due=true` is today's revision list. Soonest due first by default.",
    responses=error_responses(401, 422),
)
def list_questions(
    _: CurrentUser, db: DbSession, params: Annotated[QuestionSearchParams, Query()]
) -> Envelope[list[QuestionResponse]]:
    questions, total = service.search_questions(db, params)
    return success_response(
        [QuestionResponse.model_validate(q) for q in questions], meta=page_meta(params, total)
    )


@router.post(
    "",
    summary="Add a question",
    status_code=status.HTTP_201_CREATED,
    responses=error_responses(401, 404, 422),
)
def create_question(
    body: QuestionCreate, _: CurrentUser, db: DbSession
) -> Envelope[QuestionResponse]:
    question = service.create_question(db, body)
    return success_response(QuestionResponse.model_validate(question), message="Question added.")


@router.get("/{question_id}", summary="Question details", responses=error_responses(401, 404))
def get_question(question_id: str, _: CurrentUser, db: DbSession) -> Envelope[QuestionResponse]:
    question = service.get_question(db, question_id)
    return success_response(QuestionResponse.model_validate(question))


@router.patch(
    "/{question_id}",
    summary="Edit a question",
    description="Only the fields sent change. The revision schedule is kept.",
    responses=error_responses(401, 404, 422),
)
def update_question(
    question_id: str, body: QuestionUpdate, _: CurrentUser, db: DbSession
) -> Envelope[QuestionResponse]:
    question = service.update_question(db, question_id, body)
    return success_response(QuestionResponse.model_validate(question), message="Question updated.")


@router.delete("/{question_id}", summary="Delete a question", responses=error_responses(401, 404))
def delete_question(question_id: str, _: CurrentUser, db: DbSession) -> Envelope[None]:
    service.delete_question(db, question_id)
    return success_response(None, message="Question deleted.")


@router.post(
    "/{question_id}/review",
    summary="Mark a due question knew or forgot",
    description=(
        "`knew` moves it up a box: due again in 1, 3, 7, 14, then 30 days. `forgot` returns it "
        "to box 0, due tomorrow. 409 if it is not due, so a retry cannot count twice."
    ),
    responses=error_responses(401, 404, 409, 422),
)
def review_question(
    question_id: str, body: ReviewRequest, _: CurrentUser, db: DbSession
) -> Envelope[QuestionResponse]:
    question = service.review_question(db, question_id, body.result)
    return success_response(QuestionResponse.model_validate(question), message="Review saved.")
