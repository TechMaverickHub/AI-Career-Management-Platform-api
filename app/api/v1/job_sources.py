"""Job feeds, collection runs and market insights (016).

Registered before the jobs router, so `/jobs/feeds` is not taken for a job id.
"""

from fastapi import APIRouter, BackgroundTasks, Request, Response, status

from app.core.database import DbSession
from app.core.dependencies import CurrentUser, JobSources
from app.schemas.common import Envelope, error_responses, success_response
from app.schemas.job_feeds import (
    CollectionRunResponse,
    JobFeedCreate,
    JobFeedResponse,
    JobFeedUpdate,
    MarketInsightsResponse,
    RefreshResponse,
)
from app.services import job_collection_service, job_feed_service, market_insights_service

router = APIRouter(prefix="/jobs", tags=["jobs"])


@router.get("/feeds", summary="Job feeds", responses=error_responses(401))
def list_feeds(_: CurrentUser, db: DbSession) -> Envelope[list[JobFeedResponse]]:
    feeds = job_feed_service.list_feeds(db)
    return success_response([JobFeedResponse.model_validate(f) for f in feeds])


@router.post(
    "/feeds",
    summary="Add a company board to collect jobs from",
    description=(
        "**201**. `provider` `greenhouse` (board token from "
        "`boards.greenhouse.io/{board}`) or `lever` (site from `jobs.lever.co/{board}`); both "
        "are official public read-only APIs. Only the board name is ever sent. 409 if added "
        "already."
    ),
    status_code=status.HTTP_201_CREATED,
    responses=error_responses(401, 409, 422),
)
def create_feed(body: JobFeedCreate, _: CurrentUser, db: DbSession) -> Envelope[JobFeedResponse]:
    feed = job_feed_service.create_feed(db, body)
    return success_response(JobFeedResponse.model_validate(feed), message="Job feed added.")


@router.patch(
    "/feeds/{feed_id}",
    summary="Rename or enable/disable a feed",
    responses=error_responses(401, 404, 422),
)
def update_feed(
    feed_id: str, body: JobFeedUpdate, _: CurrentUser, db: DbSession
) -> Envelope[JobFeedResponse]:
    feed = job_feed_service.update_feed(db, feed_id, body)
    return success_response(JobFeedResponse.model_validate(feed), message="Job feed updated.")


@router.delete(
    "/feeds/{feed_id}",
    summary="Remove a feed",
    description="**204**. Its jobs stay; unrefreshed, they are archived after 30 days.",
    status_code=status.HTTP_204_NO_CONTENT,
    responses=error_responses(401, 404),
)
def delete_feed(feed_id: str, _: CurrentUser, db: DbSession) -> Response:
    job_feed_service.delete_feed(db, feed_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/refresh",
    summary="Collect jobs from the enabled feeds",
    description=(
        "**202** `{run_id}`; the collection runs in the background (read it at "
        "`GET jobs/collection-runs/{id}`). Postings are deduplicated against existing jobs "
        "(URL, then company + title + description). After a feed succeeds, its open jobs it "
        "no longer lists become `expired`; open feed jobs no feed has listed for 30 days "
        "become `archived`. 409 if a run is in progress or no feed is enabled."
    ),
    status_code=status.HTTP_202_ACCEPTED,
    responses=error_responses(401, 409),
)
def refresh(
    request: Request,
    background: BackgroundTasks,
    _: CurrentUser,
    db: DbSession,
    sources: JobSources,
) -> Envelope[RefreshResponse]:
    run = job_collection_service.start_refresh(db)
    background.add_task(
        job_collection_service.run_collection, request.app.state.session_factory, sources, run.id
    )
    return success_response(RefreshResponse(run_id=run.id), message="Job collection started.")


@router.get(
    "/collection-runs/{run_id}", summary="A collection run", responses=error_responses(401, 404)
)
def get_collection_run(
    run_id: str, _: CurrentUser, db: DbSession
) -> Envelope[CollectionRunResponse]:
    run = job_collection_service.get_run(db, run_id)
    return success_response(CollectionRunResponse.model_validate(run))


@router.get(
    "/market-insights",
    summary="Aggregated market insights over open jobs",
    description="Deterministic counts: open jobs, new in 7 days, top 10 skills mentioned, "
    "locations, companies, and jobs by source. No LLM.",
    responses=error_responses(401),
)
def market_insights(_: CurrentUser, db: DbSession) -> Envelope[MarketInsightsResponse]:
    insights = market_insights_service.market_insights(db)
    return success_response(MarketInsightsResponse.model_validate(insights))
