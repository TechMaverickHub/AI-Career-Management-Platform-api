"""Applications: recorded and tracked here, never submitted by the API."""

from typing import Annotated

from fastapi import APIRouter, Query, status

from app.core.database import DbSession
from app.core.dependencies import CurrentUser
from app.schemas.applications import (
    ApplicationCreate,
    ApplicationResponse,
    ApplicationSearchParams,
    ApplicationUpdate,
)
from app.schemas.common import Envelope, error_responses, page_meta, success_response
from app.services import application_service as service

router = APIRouter(prefix="/applications", tags=["applications"])


@router.get("", summary="List applications", responses=error_responses(401, 422))
def list_applications(
    _: CurrentUser, db: DbSession, params: Annotated[ApplicationSearchParams, Query()]
) -> Envelope[list[ApplicationResponse]]:
    applications, total = service.search_applications(db, params)
    return success_response(
        [ApplicationResponse.model_validate(a) for a in applications],
        meta=page_meta(params, total),
    )


@router.post(
    "",
    summary="Record an application",
    description="With `job_id`, or with `company_name` and `role`. Nothing is submitted.",
    status_code=status.HTTP_201_CREATED,
    responses=error_responses(401, 404, 409, 422),
)
def create_application(
    body: ApplicationCreate, _: CurrentUser, db: DbSession
) -> Envelope[ApplicationResponse]:
    application = service.create_application(db, body)
    return success_response(
        ApplicationResponse.model_validate(application), message="Application recorded."
    )


@router.get("/{application_id}", summary="Application details", responses=error_responses(401, 404))
def get_application(
    application_id: str, _: CurrentUser, db: DbSession
) -> Envelope[ApplicationResponse]:
    application = service.get_application(db, application_id)
    return success_response(ApplicationResponse.model_validate(application))


@router.patch(
    "/{application_id}",
    summary="Update an application",
    description="Only the fields sent change. `status` must follow `allowed_statuses`.",
    responses=error_responses(401, 404, 409, 422),
)
def update_application(
    application_id: str, body: ApplicationUpdate, _: CurrentUser, db: DbSession
) -> Envelope[ApplicationResponse]:
    application = service.update_application(db, application_id, body)
    return success_response(
        ApplicationResponse.model_validate(application), message="Application updated."
    )


@router.delete(
    "/{application_id}", summary="Delete an application", responses=error_responses(401, 404)
)
def delete_application(application_id: str, _: CurrentUser, db: DbSession) -> Envelope[None]:
    service.delete_application(db, application_id)
    return success_response(None, message="Application deleted.")
