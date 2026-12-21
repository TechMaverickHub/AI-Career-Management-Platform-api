"""Job and company contracts."""

from datetime import UTC, datetime
from typing import Annotated, Literal, Protocol, Self
from urllib.parse import urlsplit

from pydantic import AfterValidator, AwareDatetime, BaseModel, ConfigDict, Field, model_validator

from app.models.job import EmploymentType, JobStatus, SalaryType
from app.schemas.career_profile import ExperienceYears, Salary
from app.schemas.common import PageParams
from app.schemas.job_matching import MatchScoreResponse

MAX_DESCRIPTION = 50_000


def _http_url(value: str) -> str:
    # Only web links: a javascript: or file: URL shown in the frontend would be a hazard.
    parts = urlsplit(value)
    if parts.scheme.lower() not in ("http", "https") or not parts.netloc:
        raise ValueError("must be an http or https URL")
    return value


def _to_utc(value: datetime) -> datetime:
    return value.astimezone(UTC)


# Offset required (a naive time is ambiguous), then UTC, so the import response matches
# every later read of the stored value.
UtcDatetime = Annotated[AwareDatetime, AfterValidator(_to_utc)]


class JobImportInput(BaseModel):
    """A job description entered by hand. Only title, company and description are required."""

    # Stripping runs before the length checks, so "   " fails min_length=1.
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    title: Annotated[str, Field(min_length=1, max_length=200)]
    company_name: Annotated[str, Field(min_length=1, max_length=200)]
    description: Annotated[str, Field(min_length=1, max_length=MAX_DESCRIPTION)]
    company_website: Annotated[str, Field(max_length=500), AfterValidator(_http_url)] | None = None
    company_industry: Annotated[str, Field(min_length=1, max_length=100)] | None = None
    location: Annotated[str, Field(min_length=1, max_length=200)] | None = None
    experience_min: ExperienceYears | None = None
    experience_max: ExperienceYears | None = None
    salary_min: Salary | None = None
    salary_max: Salary | None = None
    salary_type: SalaryType | None = None
    employment_type: EmploymentType | None = None
    job_url: Annotated[str, Field(max_length=2000), AfterValidator(_http_url)] | None = None
    published_at: UtcDatetime | None = None
    expires_at: UtcDatetime | None = None

    @model_validator(mode="after")
    def _check_ranges(self) -> Self:
        check_job_ranges(self)
        return self


class JobUpdate(BaseModel):
    """Partial update: only the fields sent change; null clears an optional field."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    title: Annotated[str, Field(min_length=1, max_length=200)] | None = None
    company_name: Annotated[str, Field(min_length=1, max_length=200)] | None = None
    description: Annotated[str, Field(min_length=1, max_length=MAX_DESCRIPTION)] | None = None
    location: Annotated[str, Field(min_length=1, max_length=200)] | None = None
    experience_min: ExperienceYears | None = None
    experience_max: ExperienceYears | None = None
    salary_min: Salary | None = None
    salary_max: Salary | None = None
    salary_type: SalaryType | None = None
    employment_type: EmploymentType | None = None
    job_url: Annotated[str, Field(max_length=2000), AfterValidator(_http_url)] | None = None
    published_at: UtcDatetime | None = None
    expires_at: UtcDatetime | None = None
    # "applied" follows the application and is never set here.
    status: Literal["new", "active", "archived", "expired", "manual_review"] | None = None

    @model_validator(mode="after")
    def _required_fields_not_null(self) -> Self:
        # Absent means "leave as is"; an explicit null on a required field is a mistake.
        for field in ("title", "company_name", "description", "status"):
            if field in self.model_fields_set and getattr(self, field) is None:
                raise ValueError(f"{field} cannot be null")
        return self


class JobRanges(Protocol):
    """The fields the range rules read: the import body, or the merged state of an update."""

    experience_min: float | None
    experience_max: float | None
    salary_min: int | None
    salary_max: int | None
    salary_type: str | None
    published_at: datetime | None
    expires_at: datetime | None


def check_job_ranges(job: JobRanges) -> None:
    """Raise ValueError if a min/max pair or the dates are reversed, or a salary has no type."""
    _check_order(job.experience_min, job.experience_max, "experience_min", "experience_max")
    _check_order(job.salary_min, job.salary_max, "salary_min", "salary_max")
    _check_order(job.published_at, job.expires_at, "published_at", "expires_at")
    has_salary = job.salary_min is not None or job.salary_max is not None
    if has_salary and job.salary_type is None:
        raise ValueError("salary_type is required when a salary is given")


def _check_order[T: (float, int, datetime)](
    low: T | None, high: T | None, low_name: str, high_name: str
) -> None:
    if low is not None and high is not None and low > high:
        raise ValueError(f"{low_name} must not be greater than {high_name}")


JobSort = Literal[
    "collected_at",
    "-collected_at",
    "published_at",
    "-published_at",
    "title",
    "-title",
    "match_score",
    "-match_score",
]


class JobSearchParams(PageParams):
    """Query parameters of GET /jobs. Extends PageParams so the route has a single query model."""

    q: Annotated[str, Field(max_length=200)] | None = None
    company: Annotated[str, Field(max_length=200)] | None = None
    location: Annotated[str, Field(max_length=200)] | None = None
    status: JobStatus | None = None
    # On the latest score; unscored jobs are left out when this is given.
    min_score: Annotated[int, Field(ge=0, le=100)] | None = None
    sort: JobSort = "-collected_at"


class CompanySummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    website: str | None
    industry: str | None


class JobSummary(BaseModel):
    """A job in a list: everything but the description, which can be 50,000 characters."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    title: str
    company: CompanySummary
    location: str | None
    experience_min: float | None
    experience_max: float | None
    salary_min: int | None
    salary_max: int | None
    salary_type: str | None
    employment_type: str | None
    job_url: str | None
    status: str
    published_at: datetime | None
    collected_at: datetime
    expires_at: datetime | None
    match_score: int | None  # the latest overall score; null until evaluated


class JobSourceResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    source_name: str
    source_url: str | None
    first_seen_at: datetime
    last_seen_at: datetime


class JobDetail(JobSummary):
    description: str
    sources: list[JobSourceResponse]
    latest_match: MatchScoreResponse | None
    created_at: datetime
    updated_at: datetime
