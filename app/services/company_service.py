"""Companies are matched by name key, never duplicated by spelling."""

from sqlalchemy.orm import Session

from app.models.company import Company
from app.repositories import companies_repository as repository
from app.utils.deduplication import normalise_text


def company_key(name: str) -> str:
    return normalise_text(name)


def find_or_create(
    session: Session, name: str, website: str | None = None, industry: str | None = None
) -> Company:
    """The company with this name's key, created if new. Details given fill empty fields and
    never overwrite: the first value the user entered wins."""
    key = company_key(name)
    company = repository.get_by_key(session, key)
    if company is None:
        company = Company(name=name, name_key=key)
        repository.add(session, company)
    company.website = company.website or website
    company.industry = company.industry or industry
    return company
