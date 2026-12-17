from datetime import UTC, datetime, timedelta

import jwt
import pytest

from app.core import security
from app.core.exceptions import NotAuthenticatedError
from app.core.security import (
    ALGORITHM,
    create_access_token,
    decode_access_token,
    hash_password,
    verify_password,
)
from tests.conftest import PRODUCTION_PASSWORD_HASH, TEST_SECRET, make_settings

SETTINGS = make_settings()


def _encode(claims: dict, algorithm: str = ALGORITHM, key: str = TEST_SECRET) -> str:
    return jwt.encode(claims, key, algorithm=algorithm)


def _valid_claims(**overrides: object) -> dict:
    now = datetime.now(UTC)
    claims = {"sub": "user-1", "jti": "abc", "iat": now, "exp": now + timedelta(minutes=5)}
    return {**claims, "ver": 0, **overrides}


def test_password_hash_verifies_only_the_same_password(monkeypatch: pytest.MonkeyPatch) -> None:
    # The other tests use a cheap hasher (conftest); this one keeps production's parameters.
    monkeypatch.setattr(security, "_password_hash", PRODUCTION_PASSWORD_HASH)
    hashed = hash_password("correct horse battery")

    assert hashed.startswith("$argon2id$")
    assert verify_password("correct horse battery", hashed)
    assert not verify_password("correct horse batterY", hashed)


def test_token_round_trip_keeps_user_version_and_expiry() -> None:
    issued = create_access_token("user-1", 3, SETTINGS)

    claims = decode_access_token(issued.access_token, SETTINGS)

    assert claims.user_id == "user-1"
    assert claims.token_version == 3
    assert claims.expires_at > datetime.now(UTC)
    assert issued.expires_in == 3600


@pytest.mark.parametrize(
    "token",
    [
        _encode(_valid_claims(exp=datetime.now(UTC) - timedelta(seconds=1))),
        _encode(_valid_claims(), key="another-key-of-the-same-length-xxxxxxx"),
        _encode(_valid_claims(), algorithm="HS512"),
        jwt.encode(_valid_claims(), None, algorithm="none"),
        _encode({k: v for k, v in _valid_claims().items() if k != "ver"}),
        _encode(_valid_claims(ver="0")),
    ],
    ids=["expired", "wrong-key", "other-algorithm", "alg-none", "missing-ver", "ver-not-int"],
)
def test_invalid_tokens_are_rejected(token: str) -> None:
    with pytest.raises(NotAuthenticatedError):
        decode_access_token(token, SETTINGS)
