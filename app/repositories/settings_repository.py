"""Access to the single app_settings row."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.app_settings import AppSettings


def get(session: Session) -> AppSettings | None:
    return session.scalars(select(AppSettings).limit(1)).first()


def add(session: Session, row: AppSettings) -> None:
    session.add(row)
    session.flush()
