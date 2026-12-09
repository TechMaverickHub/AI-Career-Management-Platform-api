"""Auth request and response contracts, and the username and password policy."""

from typing import Annotated, Literal

from pydantic import (
    AfterValidator,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    StringConstraints,
)


def _normalise_username(value: object) -> object:
    return value.strip().lower() if isinstance(value, str) else value


# Normalised before the pattern check (StringConstraints checks the pattern on the raw
# value), matching how usernames are stored.
Username = Annotated[
    str,
    BeforeValidator(_normalise_username),
    StringConstraints(pattern=r"^[a-z0-9._-]{3,50}$"),
]
NewPassword = Annotated[str, Field(min_length=12, max_length=128)]
# Existing passwords are only length-capped: the policy may change after they were set.
GivenPassword = Annotated[str, Field(min_length=1, max_length=128)]


def _not_blank(value: str) -> str:
    if not value.strip():
        raise ValueError("must not be blank")
    return value


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CreateUserInput(StrictModel):
    username: Username
    password: Annotated[NewPassword, AfterValidator(_not_blank)]


class LoginRequest(StrictModel):
    username: Annotated[str, Field(min_length=1, max_length=50)]
    password: GivenPassword


class ChangePasswordRequest(StrictModel):
    current_password: GivenPassword
    new_password: Annotated[NewPassword, AfterValidator(_not_blank)]


class TokenResponse(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_in: int


class UserResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    username: str
