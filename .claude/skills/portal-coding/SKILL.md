---
name: portal-coding
description: How to write code in the Recruiter resume-search repo. Use before writing, changing, reviewing or committing any code, tests, scripts or docs here. Covers the branch-first workflow, consistency with existing code, reuse, the invisible standards (errors, logging, config, layout, limits, compatibility), comments, commits and the metrics gate.
---

# Coding in Recruiter

Builds on **ponytail** (use that skill too): the smallest change that fully solves the task, with no
speculative code. On top of that, the one rule that matters most here is **consistency**.

## 1. Before you write anything
1. **Branch first.** Work on `feature/<phase>-<name>` cut from `mock`. Never commit to `mock`,
   `staging` or `main`. Flow: `feature/*` → PR → `mock` → `staging` → `main` (production).
2. **Find the nearest similar file and copy its shape.** A new router looks like
   `app/api/v1/health_router.py`. A new test looks like the tests beside it. Say which file you
   followed.
3. **Look for existing code before adding any.** Grep `app/core/`, `app/services/` and
   `app/repositories/`. Reuse it, and only extract a shared helper when the second real use appears.
   Say what you reused.

## 2. The invisible standards
These can't be seen in a single file, so they are written down here. Details and reasons are in
`docs/decisions/003-errors-logging-config.md`.

| Concern | The one way |
|---|---|
| Errors | Raise an `AppError` subclass from `app/core/errors.py`. Never return error codes, never raise `HTTPException` in services, never build error JSON. Need a new kind? Add a subclass there |
| Logging | `logger = logging.getLogger(__name__)`, then `logger.info("thing.happened", extra={...})`. JSON to stdout via `app/core/logging.py`. Log the start/end of meaningful steps with counts and `latency_ms`. Never `print`, never log resume text, PII or secrets |
| Config | Add a field to `Settings` in `app/core/config.py` and read it via `get_settings()`. Env vars only. Add the key to `.env.example`. Secrets use `SecretStr` |
| Layout | `app/api/v1/` thin routers · `app/services/` logic · `app/repositories/` the only Mongo code · `app/interfaces/` Protocols for anything swappable (LLM, embedder, storage, cache) · `app/adapters/` their implementations, chosen only in `app/adapters/factory.py` · `app/models/` Pydantic · `app/core/` cross-cutting · `app/workers/` · `tests/unit`, `tests/integration`, `tests/compat` · `docs/` · `scripts/` (run as `python -m scripts.<name>`) |
| Naming | `<thing>_router.py`, `<thing>_service.py`, `<thing>_repository.py`, `interfaces/<thing>.py`, `test_<module>.py` |
| Limits | Every list/search has a cap (page ≤ 100, meaning pool 300, well under Atlas Search's 1,024 clauses per query, upload ≤ 10 MB, bulk ≤ 50). Caps live in `app/core/limits.py`. Every Mongo query uses an index: build queries with module-level builders in the repository and add them to the `assert_uses_index` test. Index definitions live only in `app/repositories/indexes.py` |
| Compatibility | `/api/v1` is additive only: no removing or renaming fields, no making optional fields required. Stored documents carry `schema_version` and old ones are upgraded on read. KB skill ids are deprecated, never deleted or renamed; skills and categories are edited in `app/kb/tech_core.toml`, then re-imported. After an additive API change run `python -m scripts.export_openapi` and commit the snapshot |

## 3. Comments
- Explain **why**, not what. Don't narrate code.
- Wherever you picked one approach over a real alternative, say which one, why, and the trade-off,
  in 1–4 lines at that spot (e.g. "precomputed ancestors instead of `$graphLookup`: reads far
  outnumber KB edits; cost is a re-tag job").
- Main functions get a short docstring covering purpose, inputs/outputs, and the errors raised.
- A decision that affects more than one file gets a record in `docs/decisions/NNN-title.md`.

## 4. Tests
- Every new function or endpoint gets unit tests in the same change: the happy path, each error path,
  and each limit.
- Outside services are faked behind `app/interfaces/` in unit tests (see `tests/fakes/`; `pdf_builder.build_pdf` makes real PDFs, so no binary fixtures). Anything
  under `tests/integration/` runs against real local Atlas (`docker compose up -d mongo`) and is part
  of the gate. Never point tests at the cloud; the fixtures refuse.
- Synthetic data comes from `scripts/synthetic_resumes.py`. Reuse it, don't hand-build bulk data.

## 5. The gate (run before saying done)
`python -m scripts.check` must print `GATE: PASS`. It runs:
ruff lint and format · mypy --strict (app + scripts) · pytest incl. integration (needs local Atlas) with coverage ≥ 85% (≥ 90% for `app/services/`) ·
radon complexity ≤ 10 per function · maintainability grade A · no duplicate blocks ≥ 6 lines ·
the compat tests · the measured search latency (p95) and precision@10 from `docs/eval/results.json`.
CI runs the same script on every PR. **After changing search** (queries, scoring, the embedder, limits),
rerun `scripts.relevance_eval` and `scripts.benchmark` on the 11k set with real vectors and commit the
results: the gate reads the last measurement, it doesn't measure.

## 6. Commits and publishing
- **One logical change per commit, with a specific message** in the form `type(scope): what changed`,
  e.g. `feat(search): add category facets to keyword search`. Types: feat, fix, test, docs, build,
  ci, chore, refactor. Never "update files" or "wip".
- Add a dated line to `docs/devlog.md` for each meaningful step.
- Publish **only to the user's GitHub repo** (`AmulyaRayabhagi05/Recruiter`) as the user's account.
  Nothing else gets pushed, deployed or uploaded unless the user asks. Confirm before creating
  repos or PRs, or deploying.
- At the end of a phase: show what was built, the gate table, the limits found and the PR link, then
  **stop and wait for approval.**
