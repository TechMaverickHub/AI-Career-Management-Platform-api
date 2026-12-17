"""Dashboard: overview figures, recent activity and detailed health."""

from fastapi import APIRouter

from app.core.database import DbSession
from app.core.dependencies import CurrentUser, LLMProviders
from app.schemas.common import Envelope, Pagination, error_responses, page_meta, success_response
from app.schemas.dashboard import AuditEventResponse, DashboardHealth, DashboardOverview
from app.services import audit_service, dashboard_service

router = APIRouter(prefix="/dashboard", tags=["dashboard"])


@router.get("/overview", summary="Headline figures", responses=error_responses(401))
def get_overview(_: CurrentUser, db: DbSession) -> Envelope[DashboardOverview]:
    return success_response(dashboard_service.overview(db))


@router.get(
    "/activity",
    summary="Recent activity from the audit log, newest first",
    responses=error_responses(401, 422),
)
def get_activity(
    _: CurrentUser, db: DbSession, page: Pagination
) -> Envelope[list[AuditEventResponse]]:
    events, total = audit_service.list_events(db, page.offset, page.page_size)
    return success_response(
        [AuditEventResponse.model_validate(event) for event in events],
        meta=page_meta(page, total),
    )


@router.get(
    "/health",
    summary="Detailed application health: database, migrations, version, providers",
    responses=error_responses(401),
)
def get_dashboard_health(
    _: CurrentUser, db: DbSession, providers: LLMProviders
) -> Envelope[DashboardHealth]:
    return success_response(dashboard_service.health(db, providers))
