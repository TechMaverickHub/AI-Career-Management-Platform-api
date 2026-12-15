"""Learning roadmaps: generate one from skill gaps and goals, read the current one, adopt items.

Generating is an agent run (agent `learning`, workflow `roadmap`). The gaps come from
deterministic job scores; the LLM only plans around them. Adopting an item creates a planned
learning activity: nothing is added to the user's learning until they choose.
The audit holds ids and counts, never roadmap text.
"""

from collections.abc import Mapping
from typing import Any

from sqlalchemy.orm import Session

from app.agents import roadmap_planner
from app.agents.execution import run_agent
from app.agents.roadmap_planner import RoadmapOutput
from app.core.exceptions import ConflictError, NotFoundError
from app.integrations.llm.base import LLMProvider
from app.models.agent import AgentRun
from app.models.learning import LearningActivity
from app.models.learning_roadmap import LearningRoadmap
from app.repositories import learning_roadmap_repository as repository
from app.schemas.learning import LearningActivityCreate
from app.services import (
    agent_run_service,
    audit_service,
    career_profile_service,
    job_matching_service,
    learning_service,
    memory_service,
    skill_service,
)
from app.services.agent_run_service import AuditEntry
from app.services.llm_service import StructuredResult
from app.utils.skill_vocabulary import canonical_key

MAX_GAPS = 10


def generate(session: Session, providers: Mapping[str, LLMProvider]) -> LearningRoadmap:
    gaps = job_matching_service.skill_gaps(session, MAX_GAPS)
    if not gaps:
        raise ConflictError(
            "No skill gaps to plan for: evaluate some open jobs first, or you already have "
            "every skill they ask for."
        )
    run = agent_run_service.start_run(session, "learning", "roadmap", None)
    session.commit()
    goals = _goals(session)
    result = run_agent(session, run, lambda: roadmap_planner.plan(session, providers, gaps, goals))
    roadmap = LearningRoadmap(
        items=[{**item.model_dump(), "adopted_activity_id": None} for item in result.value.items],
        gaps=[{"skill": gap.skill, "jobs": gap.jobs} for gap in gaps],
        agent_run_id=run.id,
    )
    repository.add(session, roadmap)
    _finish_run(session, run, result, roadmap)
    _record(
        session,
        roadmap,
        "roadmap_generated",
        "Learning roadmap generated.",
        {"run_id": run.id, "items": len(roadmap.items), "gaps": len(gaps)},
    )
    session.commit()
    return roadmap


def current(session: Session) -> LearningRoadmap:
    roadmap = repository.current(session)
    if roadmap is None:
        raise NotFoundError("Learning roadmap")
    return roadmap


def adopt(
    session: Session, roadmap_id: str, position: int
) -> tuple[LearningRoadmap, LearningActivity]:
    """Item `position` (1-based) of the current roadmap becomes a planned learning activity."""
    roadmap = repository.get(session, roadmap_id)
    if roadmap is None:
        raise NotFoundError("Learning roadmap")
    if roadmap.id != current(session).id:
        raise ConflictError(
            "This roadmap was replaced by a newer one.", field="roadmap_id", detail=roadmap.id
        )
    if not 1 <= position <= len(roadmap.items):
        raise NotFoundError("Roadmap item")
    item = roadmap.items[position - 1]
    if item["adopted_activity_id"] is not None:
        raise ConflictError(
            "This item was already adopted.", field="position", detail=item["adopted_activity_id"]
        )
    data = LearningActivityCreate(
        activity=item["activity"], skill_id=_owned_skill_id(session, item["skill"])
    )
    activity = learning_service.add_activity(session, data)
    items = [dict(entry) for entry in roadmap.items]  # a new list, so the JSON change is saved
    items[position - 1]["adopted_activity_id"] = activity.id
    roadmap.items = items
    _record(
        session,
        roadmap,
        "roadmap_item_adopted",
        "Roadmap item adopted.",
        {"position": position, "activity_id": activity.id},
    )
    session.commit()
    return roadmap, activity


def _goals(session: Session) -> dict[str, Any]:
    """What the user aims for: target roles, sanitized career goals, approved goal memories."""
    profile = career_profile_service.find_profile(session)
    snapshot = career_profile_service.build_snapshot_content(profile) if profile else {}
    memories = memory_service.active_for_context(session)
    return {
        "target_roles": snapshot.get("target_roles", []),
        "career_goals": snapshot.get("career_goals"),
        "goals": [m["content"] for m in memories if m["kind"] == "goal"],
    }


def _owned_skill_id(session: Session, skill_name: str) -> str | None:
    """Usually none (a gap is a skill the user lacks), unless they added it since."""
    key = canonical_key(skill_name)
    return next(
        (s.id for s in skill_service.all_skills(session) if canonical_key(s.name) == key), None
    )


def _finish_run(
    session: Session,
    run: AgentRun,
    result: StructuredResult[RoadmapOutput],
    roadmap: LearningRoadmap,
) -> None:
    run.provider, run.model = result.provider, result.model
    run.prompt_version = "/".join(roadmap_planner.ROADMAP_PROMPT)
    step = AuditEntry(
        "step.plan",
        validation_result={"valid": True, "model": "RoadmapOutput"},
        sources=["skill_gaps", "goals"],
        metadata={"gaps": len(roadmap.gaps), "items": len(roadmap.items)},
    )
    agent_run_service.log(session, run.id, step)
    agent_run_service.complete_run(session, run, f"learning_roadmaps:{roadmap.id}")


def _record(
    session: Session, roadmap: LearningRoadmap, action: str, summary: str, metadata: dict[str, Any]
) -> None:
    audit_service.record_event(
        session,
        f"learning.{action}",
        summary,
        entity_type="learning_roadmap",
        entity_id=roadmap.id,
        metadata=metadata,
    )
