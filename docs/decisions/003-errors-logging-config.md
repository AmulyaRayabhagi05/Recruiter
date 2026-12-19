# 003: One way to do errors, logging and config

**Status:** accepted (2026-12-18)

These are the cross-cutting choices you can't see by reading one file, so they are written down once.

| Concern | Decision | Where |
|---|---|---|
| Errors | **Exceptions, not error codes.** Raise an `AppError` subclass. One set of handlers returns RFC 7807 `application/problem+json` with a stable `code` and the `request_id` | `app/core/errors.py` |
| Logging | stdlib `logging`, **JSON lines to stdout**, short event names plus `extra=` fields. Every line has `request_id`. One access line per request with `route` (template), `status`, `latency_ms` | `app/core/logging.py`, `app/core/middleware.py` |
| Config | **Environment variables only**, read once into a typed `Settings`. `.env` locally, Space secrets in the cloud | `app/core/config.py` |

## Why
- **Errors as exceptions:** services stay free of HTTP. Clients always get one error shape, and
  unexpected errors never leak internals (the full traceback goes to the log only).
- **JSON to stdout:** every host (Docker, Spaces, Cloud Run) collects stdout. There are no log files to
  rotate and one place to look. See `docs/operations.md`.
- **Env-only config:** the same image runs in mock, staging and production. Secrets never touch git.

## Rules that follow
- Never `print`. Never log resume text, emails or the DB URI (`SecretStr`).
- Don't catch an exception just to log and re-raise. The handlers already log.
- Validation errors return field locations and messages, never the submitted values (PII).
