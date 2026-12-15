"""FastAPI dependencies shared by routers: settings, the login limiter, the LLM providers,
the current user."""

from collections.abc import Mapping
from typing import Annotated

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.core.config import Settings
from app.core.database import DbSession
from app.core.exceptions import NotAuthenticatedError
from app.core.rate_limit import FailureRateLimiter
from app.integrations.github.client import GitHubLink
from app.integrations.jobs.base import JobSourceAdapter
from app.integrations.llm.base import LLMProvider
from app.integrations.telegram.client import TelegramLink
from app.services import auth_service
from app.services.auth_service import AuthContext

# auto_error=False: a missing header gets our envelope, not FastAPI's default 403/401 body.
_bearer = HTTPBearer(auto_error=False, description="Access token from POST /auth/login")


def get_app_settings(request: Request) -> Settings:
    return request.app.state.settings


def get_login_limiter(request: Request) -> FailureRateLimiter:
    return request.app.state.login_limiter


def get_llm_providers(request: Request) -> Mapping[str, LLMProvider]:
    return request.app.state.llm_providers


AppSettings = Annotated[Settings, Depends(get_app_settings)]
LoginLimiter = Annotated[FailureRateLimiter, Depends(get_login_limiter)]
LLMProviders = Annotated[Mapping[str, LLMProvider], Depends(get_llm_providers)]


def get_job_sources(request: Request) -> Mapping[str, JobSourceAdapter]:
    return request.app.state.job_sources


JobSources = Annotated[Mapping[str, JobSourceAdapter], Depends(get_job_sources)]


def get_telegram(request: Request) -> TelegramLink | None:
    return request.app.state.telegram


Telegram = Annotated[TelegramLink | None, Depends(get_telegram)]


def get_github(request: Request) -> GitHubLink | None:
    return request.app.state.github


GitHub = Annotated[GitHubLink | None, Depends(get_github)]


def get_current_user(
    db: DbSession,
    settings: AppSettings,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> AuthContext:
    if credentials is None:
        raise NotAuthenticatedError()
    return auth_service.authenticate_token(db, settings, credentials.credentials)


CurrentUser = Annotated[AuthContext, Depends(get_current_user)]
