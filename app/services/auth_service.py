"""Authentication rules: the single user, login, token checks, logout, password change."""

from dataclasses import dataclass

from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.exceptions import AppError, FieldValidationError, NotAuthenticatedError
from app.core.rate_limit import FailureRateLimiter
from app.core.security import (
    IssuedToken,
    TokenClaims,
    create_access_token,
    decode_access_token,
    hash_password,
    spend_password_check_time,
    verify_password,
)
from app.models.auth import User
from app.models.base import utc_now
from app.repositories import auth_repository
from app.services import audit_service

LOGIN_MAX_FAILURES = 5
LOGIN_WINDOW_SECONDS = 300


class InvalidCredentialsError(AppError):
    def __init__(self) -> None:
        # One message whether the username or the password was wrong.
        super().__init__("INVALID_CREDENTIALS", "Invalid username or password.", status_code=401)


class UserAlreadyExistsError(AppError):
    def __init__(self) -> None:
        super().__init__("CONFLICT", "A user already exists; this is a single-user app.", 409)


@dataclass(frozen=True)
class AuthContext:
    user: User
    claims: TokenClaims


def create_login_limiter() -> FailureRateLimiter:
    return FailureRateLimiter(LOGIN_MAX_FAILURES, LOGIN_WINDOW_SECONDS)


def create_user(session: Session, username: str, password: str) -> User:
    """Create the one local user. Callers validate the username and password policy first."""
    if auth_repository.count_users(session) > 0:
        raise UserAlreadyExistsError()
    user = User(username=username.lower(), password_hash=hash_password(password))
    auth_repository.add_user(session, user)
    session.commit()
    return user


def login(
    session: Session,
    limiter: FailureRateLimiter,
    settings: Settings,
    username: str,
    password: str,
) -> IssuedToken:
    key = username.lower()
    limiter.check(key)
    user = auth_repository.get_user_by_username(session, key)
    if user is None:
        spend_password_check_time(password)
    if user is None or not verify_password(password, user.password_hash):
        limiter.record_failure(key)
        # No username in the event: a mistyped password can land in the username field.
        audit_service.record_event(session, "auth.login_failed", "Failed login attempt.")
        session.commit()  # nothing else to commit with: the request ends in an error
        raise InvalidCredentialsError()
    limiter.reset(key)
    audit_service.record_event(
        session, "auth.login", "Logged in.", entity_type="user", entity_id=user.id
    )
    session.commit()
    return create_access_token(user.id, user.token_version, settings)


def authenticate_token(session: Session, settings: Settings, token: str) -> AuthContext:
    claims = decode_access_token(token, settings)
    if auth_repository.is_token_revoked(session, claims.jti):
        raise NotAuthenticatedError()
    user = auth_repository.get_user_by_id(session, claims.user_id)
    # A password change bumps token_version, which invalidates every older token at once.
    if user is None or user.token_version != claims.token_version:
        raise NotAuthenticatedError()
    return AuthContext(user=user, claims=claims)


def logout(session: Session, auth: AuthContext) -> None:
    auth_repository.add_revoked_token(session, auth.claims.jti, auth.claims.expires_at)
    # Revoked tokens are only needed until they expire; purging here keeps the table small.
    auth_repository.delete_expired_revoked_tokens(session, utc_now())
    audit_service.record_event(
        session, "auth.logout", "Logged out.", entity_type="user", entity_id=auth.user.id
    )
    session.commit()


def change_password(
    session: Session, auth: AuthContext, current_password: str, new_password: str
) -> None:
    if not verify_password(current_password, auth.user.password_hash):
        raise FieldValidationError("body.current_password", "is incorrect")
    if new_password == current_password:
        raise FieldValidationError("body.new_password", "must differ from the current password")
    auth.user.password_hash = hash_password(new_password)
    auth.user.token_version += 1
    audit_service.record_event(
        session,
        "auth.password_changed",
        "Password changed; all sessions were signed out.",
        entity_type="user",
        entity_id=auth.user.id,
    )
    session.commit()
