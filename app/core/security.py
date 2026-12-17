"""Password hashing (argon2id) and JWT access tokens."""

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from functools import cache

import jwt
from pwdlib import PasswordHash

from app.core.config import Settings
from app.core.exceptions import NotAuthenticatedError

ALGORITHM = "HS256"
REQUIRED_CLAIMS = ["sub", "jti", "iat", "exp", "ver"]

_password_hash = PasswordHash.recommended()


@dataclass(frozen=True)
class IssuedToken:
    access_token: str
    expires_in: int


@dataclass(frozen=True)
class TokenClaims:
    user_id: str
    jti: str
    token_version: int
    expires_at: datetime


def hash_password(password: str) -> str:
    return _password_hash.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    return _password_hash.verify(password, password_hash)


@cache
def _dummy_hash() -> str:
    return _password_hash.hash("timing-equaliser-not-a-real-password")


def spend_password_check_time(password: str) -> None:
    """Run one verification for an unknown user, so response time does not reveal it."""
    _password_hash.verify(password, _dummy_hash())


def create_access_token(
    user_id: str, token_version: int, settings: Settings, now: datetime | None = None
) -> IssuedToken:
    issued_at = now or datetime.now(UTC)
    lifetime = timedelta(minutes=settings.jwt_expires_minutes)
    claims = {
        "sub": user_id,
        "jti": uuid.uuid4().hex,
        "iat": issued_at,
        "exp": issued_at + lifetime,
        "ver": token_version,
    }
    token = jwt.encode(claims, settings.jwt_secret_key.get_secret_value(), algorithm=ALGORITHM)
    return IssuedToken(access_token=token, expires_in=int(lifetime.total_seconds()))


def decode_access_token(token: str, settings: Settings) -> TokenClaims:
    """Verify signature, expiry and required claims; every failure is NotAuthenticatedError."""
    try:
        claims = jwt.decode(
            token,
            settings.jwt_secret_key.get_secret_value(),
            algorithms=[ALGORITHM],  # a fixed list rejects `alg: none` and algorithm swaps
            options={"require": REQUIRED_CLAIMS},
        )
    except jwt.InvalidTokenError as exc:
        raise NotAuthenticatedError() from exc

    token_version = claims["ver"]
    if not isinstance(token_version, int) or not isinstance(claims["sub"], str):
        raise NotAuthenticatedError()
    return TokenClaims(
        user_id=claims["sub"],
        jti=str(claims["jti"]),
        token_version=token_version,
        expires_at=datetime.fromtimestamp(claims["exp"], UTC),
    )
