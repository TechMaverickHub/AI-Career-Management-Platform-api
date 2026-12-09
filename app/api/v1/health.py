"""Public health check: the app is up and the database answers."""

from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel

from app.core.database import DbSession, check_database
from app.schemas.common import Envelope, ErrorEnvelope, success_response

router = APIRouter(tags=["health"])


class HealthData(BaseModel):
    status: Literal["ok"]
    database: Literal["ok"]


@router.get(
    "/health",
    summary="Health check (public)",
    responses={503: {"model": ErrorEnvelope, "description": "Database unreachable"}},
)
def get_health(db: DbSession) -> Envelope[HealthData]:
    check_database(db)
    return success_response(HealthData(status="ok", database="ok"))
