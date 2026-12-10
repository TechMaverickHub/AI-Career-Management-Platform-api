"""Deterministic match scores of a job against the user's profile and skills.

Every evaluation is a new row, so scores from older model versions stay comparable; the
newest row is the job's current score.
"""

from datetime import datetime
from typing import Any

from sqlalchemy import JSON, CheckConstraint, ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, UUIDPk, utc_now

FACTOR_COLUMNS = (
    "technical_fit",
    "experience_fit",
    "role_relevance",
    "location_fit",
    "salary_fit",
    "company_quality",
)


def _range_check(column: str) -> CheckConstraint:
    return CheckConstraint(f"{column} BETWEEN 0 AND 100", name=f"{column}_range")


class JobMatchScore(Base):
    __tablename__ = "job_match_scores"
    __table_args__ = tuple(_range_check(c) for c in ("overall_score", *FACTOR_COLUMNS))

    id: Mapped[UUIDPk]
    job_id: Mapped[str] = mapped_column(ForeignKey("jobs.id", ondelete="CASCADE"), index=True)
    overall_score: Mapped[int]
    technical_fit: Mapped[int]
    experience_fit: Mapped[int]
    role_relevance: Mapped[int]
    location_fit: Mapped[int]
    salary_fit: Mapped[int]
    company_quality: Mapped[int]
    is_stretch: Mapped[bool] = mapped_column(default=False, server_default="0")
    matched_skills: Mapped[list[str]] = mapped_column(JSON, default=list)
    missing_skills: Mapped[list[str]] = mapped_column(JSON, default=list)
    # [{factor, reason}]: factors scored neutrally because data was missing.
    uncertainty: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    # Written by the LLM in a later task; it never changes the score.
    explanation: Mapped[str | None] = mapped_column(Text)
    scoring_model_version: Mapped[str] = mapped_column(String(20))
    evaluated_at: Mapped[datetime] = mapped_column(default=utc_now, index=True)
