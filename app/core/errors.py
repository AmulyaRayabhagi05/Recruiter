"""Error handling: exceptions, not error codes.

Services raise an `AppError` subclass. One set of handlers (registered in
`app.main`) turns every error into an RFC 7807 `application/problem+json` body:

    {"type": "about:blank", "title": "...", "status": 404,
     "code": "not_found", "detail": "...", "request_id": "..."}

`code` is stable and safe for clients to branch on. `detail` is for humans.
Routers and services never build error responses or raise HTTPException themselves.
"""

import logging
from http import HTTPStatus
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.logging import request_id_var

logger = logging.getLogger(__name__)

PROBLEM_JSON = "application/problem+json"


class AppError(Exception):
    """Base for every expected error. Subclasses set `status` and `code`."""

    status: int = HTTPStatus.INTERNAL_SERVER_ERROR
    code: str = "internal_error"

    def __init__(self, detail: str) -> None:
        super().__init__(detail)
        self.detail = detail


class NotFoundError(AppError):
    status = HTTPStatus.NOT_FOUND
    code = "not_found"


class UnauthorizedError(AppError):
    status = HTTPStatus.UNAUTHORIZED
    code = "unauthorized"


class ConflictError(AppError):
    """The request clashes with existing data (e.g. an external id already in use)."""

    status = HTTPStatus.CONFLICT
    code = "conflict"


# Named InputValidationError, not ValidationError, so it never shadows pydantic's.
class InputValidationError(AppError):
    status = HTTPStatus.UNPROCESSABLE_ENTITY
    code = "invalid_input"


class UnsupportedFileError(AppError):
    status = HTTPStatus.UNSUPPORTED_MEDIA_TYPE
    code = "unsupported_file"


class PayloadTooLargeError(AppError):
    status = HTTPStatus.REQUEST_ENTITY_TOO_LARGE
    code = "payload_too_large"


class UpstreamError(AppError):
    """An outside service (LLM, storage, DB) failed. Logged at ERROR."""

    status = HTTPStatus.BAD_GATEWAY
    code = "upstream_error"


def problem_response(
    status: int, code: str, detail: str, extra: dict[str, Any] | None = None
) -> JSONResponse:
    """Build the one error body shape the API ever returns."""
    body: dict[str, Any] = {
        "type": "about:blank",
        "title": HTTPStatus(status).phrase,
        "status": status,
        "code": code,
        "detail": detail,
        "request_id": request_id_var.get(),
    }
    if extra:
        body.update(extra)
    return JSONResponse(body, status_code=status, media_type=PROBLEM_JSON)


async def _handle_app_error(_: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, AppError)  # noqa: S101  (registered for AppError only)
    # 5xx means something needs a human; 4xx is the caller's mistake.
    log = logger.error if exc.status >= HTTPStatus.INTERNAL_SERVER_ERROR else logger.info
    log("app_error", extra={"code": exc.code, "status": exc.status})
    return problem_response(exc.status, exc.code, exc.detail)


async def _handle_validation(_: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, RequestValidationError)  # noqa: S101
    # Only location + message: echoing the input back could leak resume PII.
    errors = [{"loc": list(e["loc"]), "msg": e["msg"]} for e in exc.errors()]
    return problem_response(
        HTTPStatus.UNPROCESSABLE_ENTITY,
        "invalid_request",
        "Request validation failed",
        {"errors": errors},
    )


async def _handle_http(_: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, StarletteHTTPException)  # noqa: S101
    code = "not_found" if exc.status_code == HTTPStatus.NOT_FOUND else "http_error"
    return problem_response(exc.status_code, code, str(exc.detail))


async def _handle_unexpected(_: Request, exc: Exception) -> JSONResponse:
    # Full traceback goes to the log only. The client gets a generic message.
    logger.exception("unhandled_error", extra={"error_type": type(exc).__name__})
    return problem_response(
        HTTPStatus.INTERNAL_SERVER_ERROR, "internal_error", "Unexpected server error"
    )


def register_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(AppError, _handle_app_error)
    app.add_exception_handler(RequestValidationError, _handle_validation)
    app.add_exception_handler(StarletteHTTPException, _handle_http)
    app.add_exception_handler(Exception, _handle_unexpected)
