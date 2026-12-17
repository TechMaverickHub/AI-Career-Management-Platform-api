"""Job match score contracts."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, computed_field

from app.utils.scoring import Band, band


class UncertaintyItem(BaseModel):
    factor: str
    reason: str


class MatchScoreResponse(BaseModel):
    """A deterministic score. `explanation` is null until `POST jobs/{id}/explain`."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    job_id: str
    overall_score: int
    is_stretch: bool
    technical_fit: int
    experience_fit: int
    role_relevance: int
    location_fit: int
    salary_fit: int
    company_quality: int
    matched_skills: list[str]
    missing_skills: list[str]
    uncertainty: list[UncertaintyItem]
    explanation: str | None
    scoring_model_version: str
    evaluated_at: datetime

    @computed_field  # type: ignore[prop-decorator]
    @property
    def band(self) -> Band:
        """80-100 strong, 60-79 suitable, below 60 secondary."""
        return band(self.overall_score)


class ExplanationResponse(BaseModel):
    run_id: str  # the agent run, with its step audit at GET /assistant/runs/{id}
    score: MatchScoreResponse
