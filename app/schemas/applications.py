"""Application contracts."""

from datetime import date, datetime
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, computed_field, model_validator

from app.models.application import STATUS_TRANSITIONS, ApplicationStatus
from app.schemas.common import PageParams
from app.schemas.jobs import CompanySummary

Role = Annotated[str, Field(min_length=1, max_length=200)]
ResumeVersion = Annotated[str, Field(min_length=1, max_length=100)]
Notes = Annotated[str, Field(max_length=5000)]


class ApplicationCreate(BaseModel):
    """Either `job_id` (company and default role come from the job) or `company_name` + `role`."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    job_id: str | None = None
    company_name: Annotated[str, Field(min_length=1, max_length=200)] | None = None
    role: Role | None = None
    status: ApplicationStatus = "planned"
    application_date: date | None = None
    next_follow_up: date | None = None
    resume_version: ResumeVersion | None = None
    notes: Notes | None = None

    @model_validator(mode="after")
    def _job_or_company(self) -> Self:
        if self.job_id is not None and self.company_name is not None:
            raise ValueError("give job_id or company_name, not both")
        if self.job_id is None and (self.company_name is None or self.role is None):
            raise ValueError("company_name and role are required without job_id")
        return self


class ApplicationUpdate(BaseModel):
    """Partial update: only the fields sent change. The job and company are fixed."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    role: Role | None = None
    status: ApplicationStatus | None = None
    application_date: date | None = None
    next_follow_up: date | None = None
    resume_version: ResumeVersion | None = None
    notes: Notes | None = None

    @model_validator(mode="after")
    def _required_fields_not_null(self) -> Self:
        # Absent means "leave as is"; an explicit null on a required field is a mistake.
        for field in ("role", "status"):
            if field in self.model_fields_set and getattr(self, field) is None:
                raise ValueError(f"{field} cannot be null")
        return self


ApplicationSort = Literal[
    "updated_at",
    "-updated_at",
    "application_date",
    "-application_date",
    "next_follow_up",
    "-next_follow_up",
    "role",
    "-role",
]


class ApplicationSearchParams(PageParams):
    status: ApplicationStatus | None = None
    company: Annotated[str, Field(max_length=200)] | None = None
    follow_up_due: bool = False
    sort: ApplicationSort = "-updated_at"


class ApplicationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    job_id: str | None
    company: CompanySummary
    role: str
    status: str
    application_date: date | None
    next_follow_up: date | None
    resume_version: str | None
    notes: str | None
    created_at: datetime
    updated_at: datetime

    @computed_field  # type: ignore[prop-decorator]
    @property
    def allowed_statuses(self) -> list[str]:
        """Statuses this application may move to next; empty once final."""
        return list(STATUS_TRANSITIONS[self.status])
