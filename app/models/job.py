"""Job listings and where each was seen."""

from datetime import datetime
from typing import Literal, get_args

from sqlalchemy import CheckConstraint, ForeignKey, Index, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin, UUIDPk, enum_check, utc_now
from app.models.company import Company
from app.models.job_match import JobMatchScore

# One definition each: the Literal types the API validates, and the CHECK constraints below.
JobStatus = Literal["new", "active", "applied", "archived", "expired", "manual_review"]
SalaryType = Literal["annual", "monthly"]
EmploymentType = Literal["full_time", "part_time", "contract", "internship", "temporary"]
JOB_STATUSES: tuple[str, ...] = get_args(JobStatus)
SALARY_TYPES: tuple[str, ...] = get_args(SalaryType)
EMPLOYMENT_TYPES: tuple[str, ...] = get_args(EmploymentType)
MANUAL_SOURCE = "manual"


class Job(TimestampMixin, Base):
    __tablename__ = "jobs"
    __table_args__ = (
        enum_check("status", JOB_STATUSES),
        enum_check("salary_type", SALARY_TYPES),
        enum_check("employment_type", EMPLOYMENT_TYPES),
        CheckConstraint(
            "experience_min IS NULL OR experience_max IS NULL OR experience_min <= experience_max",
            name="experience_range",
        ),
        CheckConstraint(
            "salary_min IS NULL OR salary_max IS NULL OR salary_min <= salary_max",
            name="salary_range",
        ),
        Index("ix_jobs_status_collected_at", "status", "collected_at"),
    )

    id: Mapped[UUIDPk]
    company_id: Mapped[str] = mapped_column(ForeignKey("companies.id"), index=True)
    title: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text)
    location: Mapped[str | None] = mapped_column(String(200))
    experience_min: Mapped[float | None]
    experience_max: Mapped[float | None]
    salary_min: Mapped[int | None]
    salary_max: Mapped[int | None]
    salary_type: Mapped[str | None] = mapped_column(String(20))
    job_url: Mapped[str | None] = mapped_column(String(2000))
    employment_type: Mapped[str | None] = mapped_column(String(20))
    status: Mapped[str] = mapped_column(String(20), default="new", server_default="new")
    # SHA-256 of company key, title and description: the same JD pasted twice is one job.
    fingerprint: Mapped[str] = mapped_column(String(64), unique=True)
    published_at: Mapped[datetime | None]
    collected_at: Mapped[datetime] = mapped_column(default=utc_now)
    expires_at: Mapped[datetime | None]

    company: Mapped[Company] = relationship(lazy="joined")
    sources: Mapped[list["JobSource"]] = relationship(
        back_populates="job", cascade="all, delete-orphan", order_by="JobSource.first_seen_at"
    )
    # Newest first: the first entry is the job's current score. Rows are only ever added.
    # Scores go with their job: delete-orphan so a loaded score is deleted, never orphaned
    # with a null job_id; passive_deletes leaves unloaded ones to the FK's ON DELETE CASCADE.
    match_scores: Mapped[list[JobMatchScore]] = relationship(
        lazy="selectin",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by=(JobMatchScore.evaluated_at.desc(), JobMatchScore.id.desc()),
    )

    @property
    def latest_match(self) -> JobMatchScore | None:
        return self.match_scores[0] if self.match_scores else None

    @property
    def match_score(self) -> int | None:
        latest = self.latest_match
        return latest.overall_score if latest else None


class JobSource(Base):
    """One place a job was found. A manual import is source "manual"."""

    __tablename__ = "job_sources"
    __table_args__ = (UniqueConstraint("source_name", "source_url"),)

    id: Mapped[UUIDPk]
    job_id: Mapped[str] = mapped_column(ForeignKey("jobs.id", ondelete="CASCADE"), index=True)
    source_name: Mapped[str] = mapped_column(String(50))
    # Normalised (deduplication.normalise_url); null for a pasted JD without a link.
    source_url: Mapped[str | None] = mapped_column(String(2000), index=True)
    first_seen_at: Mapped[datetime] = mapped_column(default=utc_now)
    last_seen_at: Mapped[datetime] = mapped_column(default=utc_now)

    job: Mapped[Job] = relationship(back_populates="sources")
