"""The response and error envelopes every endpoint uses, and pagination."""

from typing import Annotated, Any, Literal

from fastapi import Query
from pydantic import BaseModel, Field

MAX_PAGE_SIZE = 100


class PageParams(BaseModel):
    """`page` / `page_size` query parameters of every list endpoint."""

    page: int = Field(1, ge=1)
    page_size: int = Field(20, ge=1, le=MAX_PAGE_SIZE)

    @property
    def offset(self) -> int:
        return (self.page - 1) * self.page_size


Pagination = Annotated[PageParams, Query()]


class PageMeta(BaseModel):
    page: int
    page_size: int
    total: int


def page_meta(params: PageParams, total: int) -> dict[str, Any]:
    return PageMeta(page=params.page, page_size=params.page_size, total=total).model_dump()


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
    403: "Forbidden",
    404: "Not found",
    409: "Conflict",
    422: "Validation error",
    429: "Too many attempts",
    500: "Server error",
    502: "External service failed",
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
