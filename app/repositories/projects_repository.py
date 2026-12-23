"""Queries for projects."""

from collections.abc import Sequence

from sqlalchemy import Select, func, select
from sqlalchemy.orm import Session

from app.models.project import Project


def add(session: Session, project: Project) -> None:
    session.add(project)
    session.flush()


def get(session: Session, project_id: str) -> Project | None:
    return session.get(Project, project_id)


def find_by_name_key(session: Session, name_key: str) -> Project | None:
    return session.scalars(select(Project).where(Project.name_key == name_key)).first()


def delete(session: Session, project: Project) -> None:
    session.delete(project)
    session.flush()


def _filtered(q: str | None) -> Select[tuple[Project]]:
    query = select(Project)
    if q:
        query = query.where(
            Project.name.icontains(q, autoescape=True)
            | Project.description.icontains(q, autoescape=True)
        )
    return query


def search(session: Session, q: str | None, offset: int, limit: int) -> Sequence[Project]:
    query = _filtered(q).order_by(Project.created_at.desc(), Project.id)
    return session.scalars(query.offset(offset).limit(limit)).all()


def count(session: Session, q: str | None) -> int:
    return session.scalar(select(func.count()).select_from(_filtered(q).subquery())) or 0
