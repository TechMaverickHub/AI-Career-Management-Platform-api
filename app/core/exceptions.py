"""Application errors and the handlers that turn every failure into the error envelope."""

import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.logging import REQUEST_ID_HEADER
from app.schemas.common import ErrorBody, ErrorDetail, ErrorEnvelope

logger = logging.getLogger(__name__)

# Fixed messages for framework errors, so clients never see framework wording or internals.
_HTTP_ERRORS: dict[int, tuple[str, str]] = {
    401: ("NOT_AUTHENTICATED", "Authentication required."),
    403: ("FORBIDDEN", "Action not permitted."),
    404: ("NOT_FOUND", "Resource not found."),
    405: ("METHOD_NOT_ALLOWED", "Method not allowed for this resource."),
}


class AppError(Exception):
    """Base for errors raised on purpose; services raise these, never HTTPException."""

    def __init__(
        self,
        code: str,
        message: str,
        status_code: int = 400,
        details: list[ErrorDetail] | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code
        self.details = details or []
        self.headers = headers


class NotAuthenticatedError(AppError):
    """Missing, invalid, expired or revoked token. One message for every cause."""

    def __init__(self) -> None:
        super().__init__(
            "NOT_AUTHENTICATED",
            "Authentication required.",
            status_code=401,
            headers={"WWW-Authenticate": "Bearer"},
        )


class FieldValidationError(AppError):
    """A server-side check on one input field failed (the input passed schema validation)."""

    def __init__(self, field: str, message: str) -> None:
        super().__init__(
            "VALIDATION_ERROR",
            "Invalid request.",
            status_code=422,
            details=[ErrorDetail(field=field, message=message)],
        )


class NotFoundError(AppError):
    def __init__(self, resource: str) -> None:
        super().__init__("NOT_FOUND", f"{resource} not found.", status_code=404)


class ConflictError(AppError):
    """The request is valid but clashes with existing data or the current state."""

    def __init__(self, message: str, field: str | None = None, detail: str | None = None) -> None:
        details = [ErrorDetail(field=field, message=detail)] if detail else None
        super().__init__("CONFLICT", message, status_code=409, details=details)


class ApprovalRequiredError(AppError):
    """A sensitive change was attempted directly; it needs an approval (api-spec error table).

    With `recommendation_id`, a second detail names the approval draft that was created.
    """

    def __init__(
        self, message: str, field: str, detail: str, recommendation_id: str | None = None
    ) -> None:
        details = [ErrorDetail(field=field, message=detail)]
        if recommendation_id:
            details.append(ErrorDetail(field="recommendation_id", message=recommendation_id))
        super().__init__("APPROVAL_REQUIRED", message, status_code=409, details=details)


class ProviderUnavailableError(AppError):
    """Every allowed LLM provider failed (after retries and the fallback)."""

    def __init__(self) -> None:
        super().__init__(
            "PROVIDER_UNAVAILABLE", "The AI provider is unavailable. Try again later.", 503
        )


class IntegrationError(AppError):
    """An external service (Telegram, GitHub) failed. `details[0]` names it and the kind."""

    def __init__(self, integration: str, kind: str) -> None:
        super().__init__(
            "INTEGRATION_ERROR",
            f"{integration.capitalize()} could not complete the request.",
            502,
            details=[ErrorDetail(field=integration, message=kind)],
        )


class ProviderQuotaExceededError(AppError):
    """A free-tier quota is used up. The call stops: there is never a paid fallback."""

    def __init__(self, provider: str) -> None:
        super().__init__(
            "PROVIDER_QUOTA_EXCEEDED",
            "The AI provider's free quota is used up. Try later or switch the primary provider.",
            503,
            details=[ErrorDetail(field="provider", message=provider)],
        )


class RateLimitedError(AppError):
    def __init__(self, retry_after_seconds: int) -> None:
        super().__init__(
            "RATE_LIMITED",
            "Too many attempts. Try again later.",
            status_code=429,
            headers={"Retry-After": str(retry_after_seconds)},
        )


def error_response(
    status_code: int,
    code: str,
    message: str,
    details: list[ErrorDetail] | None = None,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    body = ErrorEnvelope(error=ErrorBody(code=code, message=message, details=details or []))
    return JSONResponse(status_code=status_code, content=body.model_dump(), headers=headers)


async def handle_app_error(request: Request, exc: AppError) -> JSONResponse:
    return error_response(exc.status_code, exc.code, exc.message, exc.details, exc.headers)


async def handle_validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
    # Only location and message: echoing the input could return a password or token.
    details = [
        ErrorDetail(field=".".join(str(part) for part in error["loc"]), message=error["msg"])
        for error in exc.errors()
    ]
    return error_response(422, "VALIDATION_ERROR", "Invalid request.", details)


async def handle_http_exception(request: Request, exc: StarletteHTTPException) -> JSONResponse:
    code, message = _HTTP_ERRORS.get(exc.status_code, ("HTTP_ERROR", "Request failed."))
    return error_response(exc.status_code, code, message, headers=exc.headers)


async def handle_unexpected_error(request: Request, exc: Exception) -> JSONResponse:
    request_id = getattr(request.state, "request_id", None)
    logger.exception("unhandled error", extra={"request_id": request_id})
    headers = {REQUEST_ID_HEADER: request_id} if request_id else None
    return error_response(500, "INTERNAL_ERROR", "An unexpected error occurred.", headers=headers)


def register_exception_handlers(app: FastAPI) -> None:
    app.add_exception_handler(AppError, handle_app_error)
    app.add_exception_handler(RequestValidationError, handle_validation_error)
    app.add_exception_handler(StarletteHTTPException, handle_http_exception)
    app.add_exception_handler(Exception, handle_unexpected_error)
