"""Scheduled jobs started over HTTP (task 022)."""

from pydantic import BaseModel


class JobRunResponse(BaseModel):
    job: str
    summary: str
