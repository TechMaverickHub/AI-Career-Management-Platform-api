"""Queries for companies."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.company import Company


def add(session: Session, company: Company) -> None:
    session.add(company)
    session.flush()


def get_by_key(session: Session, name_key: str) -> Company | None:
    return session.scalar(select(Company).where(Company.name_key == name_key))
