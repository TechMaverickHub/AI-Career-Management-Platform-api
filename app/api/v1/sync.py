"""GitHub synchronisation (018). Configured in `.env` and Windows Credential Manager."""

from typing import Annotated

from fastapi import APIRouter, Query

from app.core.database import DbSession
from app.core.dependencies import CurrentUser, GitHub
from app.schemas.common import Envelope, PageParams, error_responses, page_meta, success_response
from app.schemas.sync import (
    PullResponse,
    PushResponse,
    ResolveConflictInput,
    SyncEventResponse,
    SyncStatusResponse,
)
from app.services import sync_service

router = APIRouter(prefix="/sync", tags=["sync"])


@router.post(
    "/github/push",
    summary="Push sanitized records to the sync repository",
    description=(
        "Writes `sync/profile.json` (no salary), `sync/skills.json` (no evidence) and "
        "`sync/update_queue.json` (approved Naukri updates waiting), every string through "
        "`sanitize_text`. Unchanged content is not pushed again. A file someone else changed "
        "is not overwritten: it becomes a `conflict` event. 502 `INTEGRATION_ERROR` if no "
        "file could be written; 409 if not configured."
    ),
    responses=error_responses(401, 409, 502),
)
def push(_: CurrentUser, db: DbSession, github: GitHub) -> Envelope[PushResponse]:
    return success_response(PushResponse.model_validate(sync_service.push(db, github)))


@router.post(
    "/github/pull",
    summary="Apply approval decisions from the sync repository",
    description=(
        "Reads `sync/inbox/decisions.json` (`{decisions: [{recommendation_id, decision: "
        "approved|rejected}]}`) and applies each decision once, as the API would, with "
        "`decided_by: github`. One that cannot apply is a `failed` event. A file that does not "
        "match the schema → 502 `malformed`, nothing applied. 409 if not configured."
    ),
    responses=error_responses(401, 409, 502),
)
def pull(_: CurrentUser, db: DbSession, github: GitHub) -> Envelope[PullResponse]:
    return success_response(PullResponse.model_validate(sync_service.pull(db, github)))


@router.get(
    "/status",
    summary="Sync configuration, last runs and event counts",
    responses=error_responses(401),
)
def get_status(_: CurrentUser, db: DbSession, github: GitHub) -> Envelope[SyncStatusResponse]:
    return success_response(SyncStatusResponse.model_validate(sync_service.status(db, github)))


@router.get(
    "/queue",
    summary="Sync events needing attention (pending, conflict, failed)",
    responses=error_responses(401, 422),
)
def get_queue(
    _: CurrentUser, db: DbSession, params: Annotated[PageParams, Query()]
) -> Envelope[list[SyncEventResponse]]:
    events, total = sync_service.queue(db, params.offset, params.page_size)
    return success_response(
        [SyncEventResponse.model_validate(e) for e in events], meta=page_meta(params, total)
    )


@router.post(
    "/resolve-conflict",
    summary="Resolve a push conflict",
    description=(
        "`keep_local` overwrites the GitHub file with the current local record (needs GitHub; "
        "502 on failure). `keep_remote` keeps GitHub's file as the baseline; the next local "
        "change overwrites it. 404; 409 if the event is not a conflict."
    ),
    responses=error_responses(401, 404, 409, 422, 502),
)
def resolve_conflict(
    body: ResolveConflictInput, _: CurrentUser, db: DbSession, github: GitHub
) -> Envelope[SyncEventResponse]:
    event = sync_service.resolve_conflict(db, github, body.event_id, body.resolution)
    return success_response(SyncEventResponse.model_validate(event), message="Conflict resolved.")
