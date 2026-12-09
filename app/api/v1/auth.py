"""Login, logout, current user and password change."""

from fastapi import APIRouter

from app.core.database import DbSession
from app.core.dependencies import AppSettings, CurrentUser, LoginLimiter
from app.schemas.auth import ChangePasswordRequest, LoginRequest, TokenResponse, UserResponse
from app.schemas.common import Envelope, error_responses, success_response
from app.services import auth_service

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post(
    "/login",
    summary="Log in and get an access token (public)",
    responses=error_responses(401, 422, 429),
)
def login(
    body: LoginRequest, db: DbSession, settings: AppSettings, limiter: LoginLimiter
) -> Envelope[TokenResponse]:
    token = auth_service.login(db, limiter, settings, body.username, body.password)
    return success_response(
        TokenResponse(access_token=token.access_token, expires_in=token.expires_in),
        message="Logged in.",
    )


@router.post("/logout", summary="Revoke the current token", responses=error_responses(401))
def logout(auth: CurrentUser, db: DbSession) -> Envelope[None]:
    auth_service.logout(db, auth)
    return success_response(None, message="Logged out.")


@router.get("/me", summary="The current user", responses=error_responses(401))
def me(auth: CurrentUser) -> Envelope[UserResponse]:
    return success_response(UserResponse.model_validate(auth.user))


@router.post(
    "/change-password",
    summary="Change the password and revoke every existing token",
    responses=error_responses(401, 422),
)
def change_password(
    body: ChangePasswordRequest, auth: CurrentUser, db: DbSession
) -> Envelope[None]:
    auth_service.change_password(db, auth, body.current_password, body.new_password)
    return success_response(None, message="Password changed. Log in again.")
