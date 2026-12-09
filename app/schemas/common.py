"""The response and error envelopes every endpoint uses."""

from typing import Any, Literal

from pydantic import BaseModel, Field


class Envelope[DataT](BaseModel):
    success: Literal[True] = True
    data: DataT
    message: str = "OK"
    meta: dict[str, Any] = Field(default_factory=dict)


class ErrorDetail(BaseModel):
    field: str | None = None
    message: str


class ErrorBody(BaseModel):
    code: str
    message: str
    details: list[ErrorDetail] = Field(default_factory=list)


class ErrorEnvelope(BaseModel):
    success: Literal[False] = False
    error: ErrorBody


_ERROR_DESCRIPTIONS = {
    401: "Not authenticated",
    409: "Conflict",
    422: "Validation error",
    429: "Too many attempts",
    503: "Service unavailable",
}


def error_responses(*status_codes: int) -> dict[int | str, dict[str, Any]]:
    """OpenAPI `responses=` entries documenting the error envelope for these status codes."""
    return {
        code: {"model": ErrorEnvelope, "description": _ERROR_DESCRIPTIONS[code]}
        for code in status_codes
    }


def success_response[DataT](
    data: DataT, message: str = "OK", meta: dict[str, Any] | None = None
) -> Envelope[DataT]:
    return Envelope[DataT](data=data, message=message, meta=meta or {})
