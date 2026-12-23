"""The user's projects and question proposals for them."""

from typing import Annotated

from fastapi import APIRouter, Query, status

from app.core.database import DbSession
from app.core.dependencies import CurrentUser, LLMProviders
from app.schemas.common import Envelope, error_responses, page_meta, success_response
from app.schemas.projects import (
    ProjectCreate,
    ProjectResponse,
    ProjectSearchParams,
    ProjectUpdate,
    QuestionProposalsResponse,
)
from app.services import project_service as service

router = APIRouter(prefix="/projects", tags=["projects"])


@router.get("", summary="List projects, newest first", responses=error_responses(401, 422))
def list_projects(
    _: CurrentUser, db: DbSession, params: Annotated[ProjectSearchParams, Query()]
) -> Envelope[list[ProjectResponse]]:
    projects, total = service.search_projects(db, params)
    return success_response(
        [ProjectResponse.model_validate(p) for p in projects], meta=page_meta(params, total)
    )


@router.post(
    "",
    summary="Add a project",
    status_code=status.HTTP_201_CREATED,
    responses=error_responses(401, 409, 422),
)
def create_project(body: ProjectCreate, _: CurrentUser, db: DbSession) -> Envelope[ProjectResponse]:
    project = service.create_project(db, body)
    return success_response(ProjectResponse.model_validate(project), message="Project added.")


@router.get("/{project_id}", summary="Project details", responses=error_responses(401, 404))
def get_project(project_id: str, _: CurrentUser, db: DbSession) -> Envelope[ProjectResponse]:
    return success_response(ProjectResponse.model_validate(service.get_project(db, project_id)))


@router.patch(
    "/{project_id}",
    summary="Edit a project",
    description="Only the fields sent change.",
    responses=error_responses(401, 404, 409, 422),
)
def update_project(
    project_id: str, body: ProjectUpdate, _: CurrentUser, db: DbSession
) -> Envelope[ProjectResponse]:
    project = service.update_project(db, project_id, body)
    return success_response(ProjectResponse.model_validate(project), message="Project updated.")


@router.delete(
    "/{project_id}",
    summary="Delete a project (its questions are kept)",
    responses=error_responses(401, 404),
)
def delete_project(project_id: str, _: CurrentUser, db: DbSession) -> Envelope[None]:
    service.delete_project(db, project_id)
    return success_response(None, message="Project deleted.")


@router.post(
    "/{project_id}/questions/generate",
    summary="Propose interview questions about a project (nothing is saved)",
    description=(
        "Save the chosen ones with `POST /questions` and `project_id`. 409 if the project has "
        "no description and no tech stack. 503 `PROVIDER_UNAVAILABLE` or "
        "`PROVIDER_QUOTA_EXCEEDED`."
    ),
    responses=error_responses(401, 404, 409, 503),
)
def generate_questions(
    project_id: str, _: CurrentUser, db: DbSession, providers: LLMProviders
) -> Envelope[QuestionProposalsResponse]:
    questions = service.propose_questions(db, providers, project_id)
    data = QuestionProposalsResponse(questions=questions)
    return success_response(data, message="Questions proposed.")
