"""Skill and evidence contracts."""

from datetime import datetime
from typing import Annotated, Any, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.models.skill import EvidenceSourceType, Proficiency, VerificationStatus
from app.schemas.common import PageParams

SkillName = Annotated[str, Field(min_length=1, max_length=100)]
Category = Annotated[str, Field(min_length=1, max_length=50)]


class SkillCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: SkillName
    category: Category | None = None
    proficiency: Proficiency | None = None


class SkillUpdate(BaseModel):
    """Partial update. Verification status is set only by POST /skills/{id}/verify."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: SkillName | None = None
    category: Category | None = None
    proficiency: Proficiency | None = None

    @model_validator(mode="after")
    def _name_not_null(self) -> Self:
        if "name" in self.model_fields_set and self.name is None:
            raise ValueError("name cannot be null")
        return self


class EvidenceCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    source_type: EvidenceSourceType
    source_reference: Annotated[str, Field(min_length=1, max_length=500)] | None = None
    evidence_description: Annotated[str, Field(min_length=1, max_length=2000)]


SkillSort = Literal[
    "name", "-name", "updated_at", "-updated_at", "evidence_count", "-evidence_count"
]


class SkillSearchParams(PageParams):
    q: Annotated[str, Field(max_length=100)] | None = None
    category: Annotated[str, Field(max_length=50)] | None = None
    verification_status: VerificationStatus | None = None
    sort: SkillSort = "name"


class EvidenceResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    source_type: str
    source_reference: str | None
    evidence_description: str
    verified_at: datetime


class SkillResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    category: str | None
    proficiency: str | None
    verification_status: str
    evidence_count: int
    last_assessed_at: datetime | None
    created_at: datetime
    updated_at: datetime

    @classmethod
    def build(cls, skill: Any, evidence_count: int) -> Self:
        """evidence_count is not a column; the caller counts (in SQL for lists)."""
        data = {name: getattr(skill, name) for name in cls.model_fields if name != "evidence_count"}
        return cls.model_validate(data | {"evidence_count": evidence_count})


class VerifiedSkillResponse(SkillResponse):
    """The verify response: the skill with every piece of its evidence."""

    evidence: list[EvidenceResponse]
