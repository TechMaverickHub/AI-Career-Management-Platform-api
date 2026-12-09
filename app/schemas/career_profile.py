"""Career profile and snapshot contracts."""

from datetime import datetime
from typing import Annotated, Any

from pydantic import AfterValidator, BaseModel, ConfigDict, Field

MAX_LIST_ITEMS = 20
MAX_ITEM_LENGTH = 100
MAX_SALARY = 100_000_000  # ₹10 crore a year; anything above is a typo


def _normalise_list(items: list[str]) -> list[str]:
    """Trim, reject blanks, drop case-insensitive duplicates keeping the first spelling."""
    seen: set[str] = set()
    result: list[str] = []
    for item in items:
        value = item.strip()
        if not value:
            raise ValueError("items must not be blank")
        if value.casefold() not in seen:
            seen.add(value.casefold())
            result.append(value)
    return result


TextList = Annotated[
    list[Annotated[str, Field(max_length=MAX_ITEM_LENGTH)]],
    Field(max_length=MAX_LIST_ITEMS),
    AfterValidator(_normalise_list),
]
Salary = Annotated[int, Field(ge=0, le=MAX_SALARY)]


def _one_decimal_place(value: float) -> float:
    # Not Field(multiple_of=0.1): float remainders make 6.3 % 0.1 non-zero.
    if round(value, 1) != value:
        raise ValueError("must have at most one decimal place")
    return value


ExperienceYears = Annotated[float, Field(ge=0, le=60), AfterValidator(_one_decimal_place)]


class CareerProfileInput(BaseModel):
    """The whole profile: PUT and import replace every field."""

    model_config = ConfigDict(extra="forbid")

    target_roles: TextList = []
    experience_years: ExperienceYears | None = None
    preferred_locations: TextList = []
    preferred_company_types: TextList = []
    current_salary: Salary | None = None
    expected_salary: Salary | None = None
    career_goals: Annotated[str, Field(max_length=2000)] | None = None


class CareerProfileResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    target_roles: list[str]
    experience_years: float | None
    preferred_locations: list[str]
    preferred_company_types: list[str]
    current_salary: int | None
    expected_salary: int | None
    career_goals: str | None
    created_at: datetime
    updated_at: datetime


class ProfileSnapshotResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    profile_version: int
    source: str
    captured_at: datetime
    sanitized_content: dict[str, Any]
