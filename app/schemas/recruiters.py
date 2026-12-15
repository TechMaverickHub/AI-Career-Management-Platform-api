"""Recruiter and interaction contracts. Contact details are private and stay local."""

import re
from datetime import date, datetime
from typing import Annotated, Literal, Self

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator

from app.models.recruiter import InteractionType
from app.schemas.common import PageParams
from app.schemas.jobs import CompanySummary, UtcDatetime

# Plausibility checks that catch typos; not verification, and no extra package needed.
_EMAIL = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s.]{2,}")
_PHONE_CHARS = re.compile(r"\+?[\d\s().\-]+")
MIN_PHONE_DIGITS, MAX_PHONE_DIGITS = 6, 15  # 15: the ITU E.164 maximum


def _email(value: str) -> str:
    if not _EMAIL.fullmatch(value):
        raise ValueError("must look like name@example.com")
    return value


def _phone(value: str) -> str:
    digits = sum(char.isdigit() for char in value)
    if not _PHONE_CHARS.fullmatch(value) or not MIN_PHONE_DIGITS <= digits <= MAX_PHONE_DIGITS:
        raise ValueError("must be 6-15 digits, optionally with + ( ) - . and spaces")
    return value


Name = Annotated[str, Field(min_length=1, max_length=200)]
CompanyName = Annotated[str, Field(min_length=1, max_length=200)]
Email = Annotated[str, Field(max_length=254), AfterValidator(_email)]
Phone = Annotated[str, Field(max_length=30), AfterValidator(_phone)]
Notes = Annotated[str, Field(max_length=5000)]


class RecruiterCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: Name
    company_name: CompanyName | None = None
    email: Email | None = None
    phone: Phone | None = None
    notes: Notes | None = None


class RecruiterUpdate(BaseModel):
    """Partial update: absent fields are kept; null clears an optional one."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: Name | None = None
    company_name: CompanyName | None = None
    email: Email | None = None
    phone: Phone | None = None
    notes: Notes | None = None

    @model_validator(mode="after")
    def _name_not_null(self) -> Self:
        if "name" in self.model_fields_set and self.name is None:
            raise ValueError("name cannot be null")
        return self


RecruiterSort = Literal[
    "name", "-name", "last_contacted_at", "-last_contacted_at", "updated_at", "-updated_at"
]


class RecruiterSearchParams(PageParams):
    q: Annotated[str, Field(max_length=200)] | None = None
    company: Annotated[str, Field(max_length=200)] | None = None
    sort: RecruiterSort = "-last_contacted_at"


class RecruiterResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    company: CompanySummary | None
    email: str | None
    phone: str | None
    notes: str | None
    last_contacted_at: datetime | None
    created_at: datetime
    updated_at: datetime


class InteractionCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    interaction_type: InteractionType
    message: Annotated[str, Field(min_length=1, max_length=10_000)] | None = None
    interaction_date: UtcDatetime | None = None  # default: now
    next_follow_up: date | None = None


class InteractionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    recruiter_id: str
    interaction_type: str
    message: str | None
    interaction_date: datetime
    next_follow_up: date | None
    created_at: datetime
    extracted_actions: list["ExtractedAction"]  # found by local rules, never an LLM
    confirmation_status: str  # none, pending, confirmed, dismissed


class ExtractedAction(BaseModel):
    type: str  # send_resume, schedule_call, share_details, apply, follow_up
    due_date: date | None
    evidence: str  # the sentence it was found in (stays local)
