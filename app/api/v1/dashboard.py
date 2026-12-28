"""Dashboard: overview figures, recent activity and detailed health."""

from fastapi import APIRouter

from app.core.database import DbSession
from app.core.dependencies import CurrentUser, LLMProviders
from app.schemas.common import Envelope, Pagination, error_responses, page_meta, success_response
from app.schemas.dashboard import (
    AuditEventResponse,
    DashboardHealth,
    DashboardOverview,
    LLMCallDetail,
    LLMCallsCleared,
    LLMCallSummary,
)
from app.services import audit_service, dashboard_service, llm_log_service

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


@router.get(
    "/llm-calls",
    summary="Logged LLM calls, newest first",
    description=(
        "One entry per attempt, without text bodies. Filled only while `call_log_enabled` is on "
        "in settings; the newest 200 are kept."
    ),
    responses=error_responses(401, 422),
)
def list_llm_calls(
    _: CurrentUser, db: DbSession, page: Pagination, failed_only: bool = False
) -> Envelope[list[LLMCallSummary]]:
    rows, total = llm_log_service.list_calls(db, page.offset, page.page_size, failed_only)
    return success_response(
        [LLMCallSummary.model_validate(row) for row in rows], meta=page_meta(page, total)
    )


@router.get(
    "/llm-calls/{call_id}",
    summary="One logged LLM call: request, reply and error",
    responses=error_responses(401, 404),
)
def get_llm_call(call_id: str, _: CurrentUser, db: DbSession) -> Envelope[LLMCallDetail]:
    return success_response(LLMCallDetail.model_validate(llm_log_service.get(db, call_id)))


@router.delete("/llm-calls", summary="Clear the LLM call log", responses=error_responses(401))
def clear_llm_calls(_: CurrentUser, db: DbSession) -> Envelope[LLMCallsCleared]:
    cleared = LLMCallsCleared(deleted=llm_log_service.clear(db))
    return success_response(cleared, message="Call log cleared.")
