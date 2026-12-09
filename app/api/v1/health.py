"""Public liveness check."""

from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel

from app.schemas.common import Envelope, success_response

router = APIRouter(tags=["health"])


class HealthData(BaseModel):
    status: Literal["ok", "degraded"]


@router.get("/health", summary="Health check (public)")
def get_health() -> Envelope[HealthData]:
    return success_response(HealthData(status="ok"))
