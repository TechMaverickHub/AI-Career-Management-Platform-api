"""The career profile and its snapshot history."""

from fastapi import APIRouter

from app.core.database import DbSession
from app.core.dependencies import CurrentUser
from app.schemas.career_profile import (
    CareerProfileInput,
    CareerProfileResponse,
    ProfileSnapshotResponse,
)
from app.schemas.common import Envelope, Pagination, error_responses, page_meta, success_response
from app.services import career_profile_service as service
from app.services.career_profile_service import SnapshotSource

router = APIRouter(prefix="/career-profile", tags=["career-profile"])


def _replace(
    body: CareerProfileInput, db: DbSession, source: SnapshotSource
) -> Envelope[CareerProfileResponse]:
    profile, snapshot = service.replace_profile(db, body, source)
    return success_response(
        CareerProfileResponse.model_validate(profile),
        message="Profile saved.",
        meta={"snapshot_version": snapshot.profile_version if snapshot else None},
    )


@router.get("", summary="The career profile", responses=error_responses(401))
def get_career_profile(_: CurrentUser, db: DbSession) -> Envelope[CareerProfileResponse]:
    profile = service.get_or_create_profile(db)
    return success_response(CareerProfileResponse.model_validate(profile))


@router.put(
    "",
    summary="Replace the career profile",
    description="`meta.snapshot_version` is the new snapshot, or null if its content is unchanged.",
    responses=error_responses(401, 422),
)
def put_career_profile(
    body: CareerProfileInput, _: CurrentUser, db: DbSession
) -> Envelope[CareerProfileResponse]:
    return _replace(body, db, "manual")


@router.post(
    "/import",
    summary="Import profile data (snapshot source `import`)",
    responses=error_responses(401, 422),
)
def import_career_profile(
    body: CareerProfileInput, _: CurrentUser, db: DbSession
) -> Envelope[CareerProfileResponse]:
    return _replace(body, db, "import")


@router.get(
    "/snapshots",
    summary="Sanitized profile versions, newest first",
    responses=error_responses(401, 422),
)
def list_profile_snapshots(
    _: CurrentUser, db: DbSession, page: Pagination
) -> Envelope[list[ProfileSnapshotResponse]]:
    snapshots, total = service.list_snapshots(db, page.offset, page.page_size)
    return success_response(
        [ProfileSnapshotResponse.model_validate(s) for s in snapshots],
        meta=page_meta(page, total),
    )
