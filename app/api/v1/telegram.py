"""Telegram delivery and commands (017). Configured in `.env`, never through the API."""

from fastapi import APIRouter

from app.core.database import DbSession
from app.core.dependencies import CurrentUser, Telegram
from app.schemas.common import Envelope, error_responses, success_response
from app.schemas.telegram import DeliveryResponse, PollResponse, TelegramStatusResponse
from app.services import telegram_service

router = APIRouter(prefix="/telegram", tags=["telegram"])


@router.get(
    "/status",
    summary="Whether Telegram is configured, and when it last ran",
    responses=error_responses(401),
)
def get_status(
    _: CurrentUser, db: DbSession, telegram: Telegram
) -> Envelope[TelegramStatusResponse]:
    result = telegram_service.status(db, telegram)
    return success_response(TelegramStatusResponse.model_validate(result))


@router.post(
    "/deliver",
    summary="Send a reminder digest",
    description=(
        "One message with counts only (e.g. `2 follow-ups due`) for the unread reminders of "
        "the last 7 days not sent before, plus the number of pending approvals. No company, "
        "role or recruiter is sent. `sent: false` when there is nothing to send. 409 if "
        "Telegram is not configured; 502 `INTEGRATION_ERROR` (`details[0]` `telegram`, kind)."
    ),
    responses=error_responses(401, 409, 502),
)
def deliver(_: CurrentUser, db: DbSession, telegram: Telegram) -> Envelope[DeliveryResponse]:
    result = telegram_service.deliver_reminders(db, telegram)
    return success_response(DeliveryResponse.model_validate(result))


@router.post(
    "/poll",
    summary="Handle new Telegram commands",
    description=(
        "Reads new messages once each. Only messages from the configured user in the "
        "configured chat, not forwarded and at most 10 minutes old, are acted on: `/pending`, "
        "`/approve <ref>`, `/reject <ref>` (profile recommendations, `decided_by: telegram`), "
        "`/help`. Others are counted as `ignored`. 409 if not configured; 502 on a "
        "Telegram failure."
    ),
    responses=error_responses(401, 409, 502),
)
def poll(_: CurrentUser, db: DbSession, telegram: Telegram) -> Envelope[PollResponse]:
    result = telegram_service.poll(db, telegram)
    return success_response(PollResponse.model_validate(result))
