"""Request middleware: request id + one access log line per request."""

import logging
import time
import uuid
from collections.abc import Awaitable, Callable

from fastapi import FastAPI, Request, Response

from app.core.logging import request_id_var

logger = logging.getLogger("app.request")

REQUEST_ID_HEADER = "X-Request-ID"
_MAX_INCOMING_ID_LEN = 64  # don't let a caller put arbitrarily long strings into our logs


def _incoming_or_new_id(request: Request) -> str:
    incoming = request.headers.get(REQUEST_ID_HEADER, "")
    if incoming and len(incoming) <= _MAX_INCOMING_ID_LEN and incoming.isprintable():
        return incoming
    return uuid.uuid4().hex


def route_template(request: Request) -> str:
    """The matched path template, e.g. /api/v1/resumes/{id}, so ids stay out of `route`
    and logs group by endpoint. Falls back to the raw path when nothing matched (404).

    FastAPI keeps an included router's prefix outside `route.path` (that only holds
    "/resumes/{id}"). Reading the prefix would mean using FastAPI's private
    `scope["fastapi"]` internals, so instead the prefix is rebuilt from the URL:
    prefixes are always literal, so they are the leading URL segments. Assumes no
    `{x:path}` params (none are used).
    """
    path = request.url.path
    route_path: str | None = getattr(request.scope.get("route"), "path", None)
    if not route_path:
        return path
    prefix_len = path.count("/") - route_path.count("/")
    return "/".join(path.split("/")[: prefix_len + 1]) + route_path


def register_request_middleware(app: FastAPI) -> None:
    @app.middleware("http")
    async def request_context(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        # Deliberately not reset in `finally`: the unhandled-error handler runs in an
        # outer middleware *after* this one exits, and still needs the id. Each request
        # sets a fresh value first, so nothing leaks between requests.
        request_id_var.set(_incoming_or_new_id(request))
        start = time.perf_counter()
        status = 500  # stays 500 if call_next raises
        try:
            response = await call_next(request)
            status = response.status_code
            response.headers[REQUEST_ID_HEADER] = request_id_var.get()
            return response
        finally:
            logger.info(
                "request",
                extra={
                    "method": request.method,
                    "route": route_template(request),
                    "status": status,
                    "latency_ms": round((time.perf_counter() - start) * 1000, 2),
                },
            )
