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


def success_response[DataT](
    data: DataT, message: str = "OK", meta: dict[str, Any] | None = None
) -> Envelope[DataT]:
    return Envelope[DataT](data=data, message=message, meta=meta or {})
