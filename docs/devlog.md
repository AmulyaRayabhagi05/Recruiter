# Dev log

One dated line per step. Newest at the bottom.

## Phase 1: Architecture (`feature/1-architecture`)

- 2026-12-18: Plan approved. `.gitignore` (blocks `.env`), `.env` (local only), `.env.example`, local pre-commit hook that refuses `.env`.
- 2026-12-18: Linked repo `AmulyaRayabhagi05/Recruiter`. Created and pushed `staging` and `mock` from `main`. Branched `feature/1-architecture` from `mock`.
- 2026-12-18: Added `docs/architecture.md` (system, ingest, search, KB and branch diagrams; MongoDB vs Postgres; speed vs accuracy; indexes; limits; free deploy stack; FR/NFR) and `README.md`.
- 2026-12-18: Added rendered architecture diagram (`docs/media/architecture.png`) to README and architecture doc.
- 2026-12-18: GitHub access fixed (`gh` login + fine-grained token with contents/PR/workflows/admin). Opened PR #1 into `mock`. Protected `main` (PR required, no force-push, no delete).

## Phase 2: Foundation (`feature/2-foundation`)

- 2026-12-18: Phase 1 approved. PR #1 merged into `mock`. Branched `feature/2-foundation` from `mock`.
- 2026-12-18: `pyproject.toml` (deps + ruff/mypy/pytest/coverage config). `app/core`: env-only `Settings`, JSON logging, `AppError` hierarchy + problem+json handlers, request-id/access-log middleware. `/api/v1/health`.
- 2026-12-18: FastAPI 0.168 keeps the router prefix outside `route.path`, so the logged route template is rebuilt from the URL (no private internals).
- 2026-12-18: Backward-compat check (`tests/compat`) + OpenAPI v1 snapshot. `scripts/check.py` metrics gate. Gate PASS: 40 tests, 100% coverage.
- 2026-12-18: Dockerfile (slim, uid 1000, port 7860, healthcheck). Smoke-tested: health 200, 404 problem+json, all logs JSON incl. uvicorn's. `docker-compose.yml` with `mongodb-atlas-local:8.0`.
- 2026-12-18: CI (`ci.yml`: gate + Docker smoke), manual `deploy.yml` to HF Spaces (not run). Decisions 001–003, `docs/operations.md`, coding skill `.claude/skills/portal-coding`.
- Note: the editable install's import hook didn't register `app` on this machine, so scripts run as `python -m scripts.<name>` from the repo root.
