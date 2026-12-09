"""FastAPI dependencies shared by routers: settings, the login limiter, the current user."""

from typing import Annotated

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.core.config import Settings
from app.core.database import DbSession
from app.core.exceptions import NotAuthenticatedError
from app.core.rate_limit import FailureRateLimiter
from app.services import auth_service
from app.services.auth_service import AuthContext

# auto_error=False: a missing header gets our envelope, not FastAPI's default 403/401 body.
_bearer = HTTPBearer(auto_error=False, description="Access token from POST /auth/login")


def get_app_settings(request: Request) -> Settings:
    return request.app.state.settings


def get_login_limiter(request: Request) -> FailureRateLimiter:
    return request.app.state.login_limiter


AppSettings = Annotated[Settings, Depends(get_app_settings)]
LoginLimiter = Annotated[FailureRateLimiter, Depends(get_login_limiter)]


def get_current_user(
    db: DbSession,
    settings: AppSettings,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> AuthContext:
    if credentials is None:
        raise NotAuthenticatedError()
    return auth_service.authenticate_token(db, settings, credentials.credentials)


CurrentUser = Annotated[AuthContext, Depends(get_current_user)]
