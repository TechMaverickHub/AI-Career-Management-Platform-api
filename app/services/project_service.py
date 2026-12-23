"""Projects, and question proposals targeted at one of them (nothing generated is stored)."""

from collections.abc import Mapping, Sequence
from typing import Any

from sqlalchemy.orm import Session

from app.agents import project_questioner
from app.core.exceptions import ConflictError, NotFoundError
from app.integrations.llm.base import LLMProvider
from app.models.project import Project
from app.repositories import projects_repository as repository
from app.repositories import questions_repository
from app.schemas.projects import (
    ProjectCreate,
    ProjectSearchParams,
    ProjectUpdate,
    ProposedQuestion,
)
from app.services import audit_service
from app.utils.deduplication import normalise_text

# Enough to steer the model away from repeats without growing the prompt without bound.
MAX_EXISTING_SENT = 30


def create_project(session: Session, data: ProjectCreate) -> Project:
    name_key = _free_name_key(session, data.name)
    project = Project(name_key=name_key, **data.model_dump())
    repository.add(session, project)
    _record(session, project.id, "added", "Project added.")
    session.commit()
    return project


def update_project(session: Session, project_id: str, data: ProjectUpdate) -> Project:
    project = get_project(session, project_id)
    changes = data.model_dump(exclude_unset=True)
    if "name" in changes:
        project.name_key = _free_name_key(session, changes["name"], project.id)
    for field, value in changes.items():
        setattr(project, field, value)
    fields = {"fields": sorted(data.model_fields_set)}
    _record(session, project.id, "updated", "Project updated.", fields)
    session.commit()
    return project


def delete_project(session: Session, project_id: str) -> None:
    project = get_project(session, project_id)
    _record(session, project.id, "deleted", "Project deleted.")
    repository.delete(session, project)
    session.commit()


def get_project(session: Session, project_id: str) -> Project:
    project = repository.get(session, project_id)
    if project is None:
        raise NotFoundError("Project")
    return project


def search_projects(session: Session, params: ProjectSearchParams) -> tuple[Sequence[Project], int]:
    found = repository.search(session, params.q, params.offset, params.page_size)
    return found, repository.count(session, params.q)


def propose_questions(
    session: Session, providers: Mapping[str, LLMProvider], project_id: str
) -> list[ProposedQuestion]:
    project = get_project(session, project_id)
    if not project.description and not project.tech_stack:
        raise ConflictError("Add a description or tech stack before generating questions.")
    existing = questions_repository.texts_for_project(session, project.id)
    facts = {
        "name": project.name,
        "role": project.role,
        "description": project.description,
        "tech_stack": project.tech_stack,
        "already_saved": existing[:MAX_EXISTING_SENT],
    }
    result = project_questioner.propose(session, providers, facts)
    known = {normalise_text(text) for text in existing}
    proposals = [q for q in result.value.questions if normalise_text(q.question) not in known]
    metadata = {"count": len(proposals), "provider": result.provider}
    _record(session, project.id, "questions_proposed", "Project questions proposed.", metadata)
    session.commit()
    return proposals


def _free_name_key(session: Session, name: str, own_id: str | None = None) -> str:
    name_key = " ".join(name.split()).casefold()
    other = repository.find_by_name_key(session, name_key)
    if other is not None and other.id != own_id:
        raise ConflictError("A project with this name already exists.")
    return name_key


def _record(
    session: Session,
    project_id: str,
    action: str,
    summary: str,
    metadata: dict[str, Any] | None = None,
) -> None:
    # Field names and counts only: the text is the user's.
    audit_service.record_event(
        session,
        f"project.{action}",
        summary,
        entity_type="project",
        entity_id=project_id,
        metadata=metadata or {},
    )
