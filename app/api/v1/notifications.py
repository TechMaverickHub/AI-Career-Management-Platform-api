"""In-app notifications: listed and marked read. The system creates them (reminders)."""

from typing import Annotated

from fastapi import APIRouter, Query

from app.core.database import DbSession
from app.core.dependencies import CurrentUser
from app.schemas.common import Envelope, error_responses, page_meta, success_response
from app.schemas.notifications import (
    NotificationResponse,
    NotificationSearchParams,
    ReadAllResponse,
)
from app.services import notification_service as service

router = APIRouter(prefix="/notifications", tags=["notifications"])


@router.get(
    "",
    summary="List notifications",
    description="Newest first. `read=false` lists unread ones.",
    responses=error_responses(401, 422),
)
def list_notifications(
    _: CurrentUser, db: DbSession, params: Annotated[NotificationSearchParams, Query()]
) -> Envelope[list[NotificationResponse]]:
    notifications, total = service.search_notifications(db, params)
    return success_response(
        [NotificationResponse.model_validate(n) for n in notifications],
        meta=page_meta(params, total),
    )


@router.patch(
    "/{notification_id}/read",
    summary="Mark a notification read",
    description="Keeps the first read time, so retrying changes nothing.",
    responses=error_responses(401, 404),
)
def mark_read(
    notification_id: str, _: CurrentUser, db: DbSession
) -> Envelope[NotificationResponse]:
    notification = service.mark_read(db, notification_id)
    return success_response(NotificationResponse.model_validate(notification))


@router.post("/read-all", summary="Mark all notifications read", responses=error_responses(401))
def mark_all_read(_: CurrentUser, db: DbSession) -> Envelope[ReadAllResponse]:
    updated = service.mark_all_read(db)
    return success_response(ReadAllResponse(updated=updated), message="All notifications read.")
