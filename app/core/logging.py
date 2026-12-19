"""Logging: one setup, JSON lines to stdout.

Why stdout + JSON: the host (Hugging Face Spaces / Docker) already collects stdout,
and JSON lines can be filtered by field (`level=ERROR`, `request_id=...`) without
a log agent. Ops look in exactly one place. See docs/operations.md.

Usage everywhere:  logger = logging.getLogger(__name__)
                   logger.info("resume.indexed", extra={"resume_id": rid, "latency_ms": 12})
Messages are short event names. Details go in `extra`. Never log resume text or PII.
"""

import json
import logging
import sys
from contextvars import ContextVar
from datetime import UTC, datetime
from typing import Any

# Set per request by the middleware in app.main; "-" outside a request (startup, jobs).
request_id_var: ContextVar[str] = ContextVar("request_id", default="-")

# Attributes every LogRecord has; anything else on the record came from `extra=`.
# color_message: uvicorn's ANSI-coloured duplicate of msg, useless in a log store.
_STANDARD_ATTRS = frozenset(vars(logging.makeLogRecord({}))) | {
    "message",
    "asctime",
    "color_message",
}


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        entry: dict[str, Any] = {
            "ts": datetime.fromtimestamp(record.created, UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "logger": record.name,
            "msg": record.getMessage(),
            "request_id": request_id_var.get(),
        }
        entry.update({k: v for k, v in vars(record).items() if k not in _STANDARD_ATTRS})
        if record.exc_info:
            entry["exc"] = self.formatException(record.exc_info)
        return json.dumps(entry, default=str)


def configure_logging(level: str = "INFO") -> None:
    """Replace any existing handlers so every log line has the same JSON shape."""
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(level.upper())
    # uvicorn installs its own plain-text handlers before importing the app. Hand its
    # loggers to the root so startup/shutdown lines are JSON like everything else.
    for name in ("uvicorn", "uvicorn.error"):
        uv = logging.getLogger(name)
        uv.handlers.clear()
        uv.propagate = True
    # uvicorn's access log would duplicate our request log in a different format.
    logging.getLogger("uvicorn.access").disabled = True
