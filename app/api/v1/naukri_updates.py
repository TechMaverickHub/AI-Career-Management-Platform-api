"""The Naukri update queue (019), for the Windows helper and the user.

Nothing here touches Naukri. The helper fills approved content and never clicks Save; the
user saves and says so; the helper records a screenshot verification (metadata only).
"""

from typing import Annotated

from fastapi import APIRouter, Query, status

from app.core.database import DbSession
from app.core.dependencies import CurrentUser
from app.models.profile_optimizer import ProfileUpdateQueueItem
from app.schemas.common import Envelope, error_responses, page_meta, success_response
from app.schemas.naukri_updates import (
    ChallengeInput,
    FailInput,
    UpdateResponse,
    UpdateSearchParams,
    VerificationInput,
)
from app.services import naukri_update_service as service

router = APIRouter(prefix="/profile-optimizer/updates", tags=["profile-optimizer"])
CONFLICT_NOTE = (
    " 404; 409 `CONFLICT` (`details[0].message` = current status) from any other status."
)


def _response(item: ProfileUpdateQueueItem) -> UpdateResponse:
    return UpdateResponse.model_validate(item)


@router.get("", summary="Naukri update queue", responses=error_responses(401, 422))
def list_updates(
    _: CurrentUser, db: DbSession, params: Annotated[UpdateSearchParams, Query()]
) -> Envelope[list[UpdateResponse]]:
    items, total = service.search(db, params.status, params.offset, params.page_size)
    return success_response([_response(i) for i in items], meta=page_meta(params, total))


@router.get(
    "/next",
    summary="The next update for the helper",
    description=(
        "Expires waiting updates approved more than 14 days ago, promotes the oldest "
        "`approved` one to `queued` if none was queued today and none is in progress, and "
        "returns the oldest `queued` update, or `data: null`."
    ),
    responses=error_responses(401),
)
def next_update(_: CurrentUser, db: DbSession) -> Envelope[UpdateResponse | None]:
    item = service.next_update(db)
    return success_response(_response(item) if item else None)


@router.get(
    "/{update_id}", summary="One update with its verifications", responses=error_responses(401, 404)
)
def get_update(update_id: str, _: CurrentUser, db: DbSession) -> Envelope[UpdateResponse]:
    return success_response(_response(service.get_update(db, update_id)))


@router.post(
    "/{update_id}/start",
    summary="Helper claims a queued update",
    description=(
        "`queued` → `local_revalidation`, then revalidated: `stale` if the recommendation is "
        "no longer approved or a newer approved update for the section exists; `expired` if "
        "approved more than 14 days ago. Atomic: a second claim gets 409." + CONFLICT_NOTE
    ),
    responses=error_responses(401, 404, 409),
)
def start(update_id: str, _: CurrentUser, db: DbSession) -> Envelope[UpdateResponse]:
    return success_response(_response(service.start(db, update_id)))


def _report_route(action: str, summary: str, description: str) -> None:
    def handler(update_id: str, _: CurrentUser, db: DbSession) -> Envelope[UpdateResponse]:
        return success_response(_response(service.report(db, update_id, action)))

    router.post(
        f"/{{update_id}}/{action}",
        summary=summary,
        description=description + CONFLICT_NOTE,
        responses=error_responses(401, 404, 409),
        name=f"update_{action}",
    )(handler)


_report_route(
    "filled",
    "Helper filled the content (never Save)",
    "`local_revalidation` → `ready_for_review`: the content is in the form for the user.",
)
_report_route(
    "saved",
    "The user clicked Save on Naukri",
    "`ready_for_review` → `user_saved`. Only the user saves; the helper then verifies.",
)
_report_route(
    "retry",
    "Queue a stopped update again",
    "`manual_action_required` or `failed` → `queued` (`queued_at` now, reason cleared).",
)
_report_route(
    "cancel",
    "Drop an update",
    "`approved`, `queued`, `ready_for_review` or `manual_action_required` → `rejected`.",
)


@router.post(
    "/{update_id}/fail",
    summary="Helper reports a failure",
    description="In progress → `failed`; `reason` is sanitized and cut to 500 characters."
    + CONFLICT_NOTE,
    responses=error_responses(401, 404, 409, 422),
)
def fail(
    update_id: str, body: FailInput, _: CurrentUser, db: DbSession
) -> Envelope[UpdateResponse]:
    return success_response(_response(service.report(db, update_id, "fail", body.reason)))


@router.post(
    "/{update_id}/challenge",
    summary="Helper stopped at a CAPTCHA, OTP or unexpected page",
    description=(
        "In progress → `manual_action_required`; the update is kept and a high-priority "
        "`naukri_action_required` notification is created. `kind`: `captcha`, `otp`, "
        "`login`, `unexpected`. Never bypassed." + CONFLICT_NOTE
    ),
    responses=error_responses(401, 404, 409, 422),
)
def challenge(
    update_id: str, body: ChallengeInput, _: CurrentUser, db: DbSession
) -> Envelope[UpdateResponse]:
    return success_response(_response(service.challenge(db, update_id, body.kind)))


@router.post(
    "/{update_id}/verification",
    summary="Record the screenshot verification",
    description=(
        "**201**. `user_saved` → `verified` if `content_matched`, else `failed`. Stores "
        "`screenshot_sha256` (64 lowercase hex), optional local `screenshot_ref`, "
        "`content_matched`, `captured_at` (offset required). No image is accepted: the "
        "screenshot stays on the user's machine." + CONFLICT_NOTE
    ),
    status_code=status.HTTP_201_CREATED,
    responses=error_responses(401, 404, 409, 422),
)
def verification(
    update_id: str, body: VerificationInput, _: CurrentUser, db: DbSession
) -> Envelope[UpdateResponse]:
    item = service.verify(
        db,
        update_id,
        body.screenshot_sha256,
        body.screenshot_ref,
        body.content_matched,
        body.captured_at,
    )
    return success_response(_response(item), message="Verification recorded.")
