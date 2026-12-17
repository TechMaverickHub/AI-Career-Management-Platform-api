"""Interview preparation: generate it as an agent run (agent `interview`, workflow
`preparation`), store it, read the newest.

Never sent to the LLM: interview feedback, strengths, weaknesses, next actions and application
notes (they may name interviewers or hold private conversations). The audit holds ids only.
"""

from collections.abc import Mapping
from typing import Any

from sqlalchemy.orm import Session

from app.agents import interview_coach
from app.agents.execution import run_agent
from app.agents.interview_coach import PreparationOutput
from app.core.exceptions import NotFoundError
from app.integrations.llm.base import LLMProvider
from app.models.agent import AgentRun
from app.models.interview import Interview
from app.models.interview_preparation import InterviewPreparation
from app.repositories import interview_preparation_repository as repository
from app.services import (
    agent_run_service,
    audit_service,
    career_profile_service,
    interview_service,
    skill_service,
)
from app.services.agent_run_service import AuditEntry
from app.services.llm_service import StructuredResult

MAX_DESCRIPTION_LENGTH = 4000


def prepare(
    session: Session, providers: Mapping[str, LLMProvider], interview_id: str
) -> InterviewPreparation:
    interview = interview_service.get_interview(session, interview_id)
    facts = _facts(session, interview)
    run = agent_run_service.start_run(session, "interview", "preparation", None)
    session.commit()
    result = run_agent(session, run, lambda: interview_coach.prepare(session, providers, facts))
    preparation = InterviewPreparation(
        interview_id=interview.id, content=result.value.model_dump(), agent_run_id=run.id
    )
    repository.add(session, preparation)
    _finish_run(session, run, result, preparation, has_job="job" in facts)
    audit_service.record_event(
        session,
        "interview.prepared",
        "Interview preparation generated.",
        entity_type="interview",
        entity_id=interview.id,
        metadata={"preparation_id": preparation.id, "run_id": run.id},
    )
    session.commit()
    return preparation


def latest(session: Session, interview_id: str) -> InterviewPreparation:
    interview_service.get_interview(session, interview_id)  # 404 for an unknown interview
    preparation = repository.latest(session, interview_id)
    if preparation is None:
        raise NotFoundError("Interview preparation")
    return preparation


def _facts(session: Session, interview: Interview) -> dict[str, Any]:
    application = interview.application
    profile = career_profile_service.find_profile(session)
    facts: dict[str, Any] = {
        "interview_type": interview.interview_type,
        "round": interview.round,
        "role": application.role,
        "company": application.company.name,
        "target_roles": list(profile.target_roles) if profile else [],
        "your_skills": [
            {"name": skill.name, "verified": skill.verification_status == "verified"}
            for skill in skill_service.all_skills(session)
        ],
    }
    job = application.job
    if job is not None:
        score = job.latest_match
        facts["job"] = {
            "title": job.title,
            "description": (job.description or "")[:MAX_DESCRIPTION_LENGTH],
            "matched_skills": score.matched_skills if score else [],
            "missing_skills": score.missing_skills if score else [],
        }
    return facts


def _finish_run(
    session: Session,
    run: AgentRun,
    result: StructuredResult[PreparationOutput],
    preparation: InterviewPreparation,
    has_job: bool,
) -> None:
    run.provider, run.model = result.provider, result.model
    run.prompt_version = "/".join(interview_coach.PREPARATION_PROMPT)
    step = AuditEntry(
        "step.prepare",
        input_reference=f"interviews:{preparation.interview_id}",
        sources=["interview", "skills", "profile", *(["job"] if has_job else [])],
        validation_result={"valid": True, "model": "PreparationOutput"},
        metadata={
            "focus_areas": len(result.value.focus_areas),
            "questions": len(result.value.questions),
        },
    )
    agent_run_service.log(session, run.id, step)
    agent_run_service.complete_run(session, run, f"interview_preparations:{preparation.id}")
