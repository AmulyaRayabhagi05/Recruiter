# Dev log

One dated line per step. Newest at the bottom.

## Phase 1: Architecture (`feature/1-architecture`)

- 2026-12-18: Plan approved. `.gitignore` (blocks `.env`), `.env` (local only), `.env.example`, local pre-commit hook that refuses `.env`.
- 2026-12-18: Linked repo `AmulyaRayabhagi05/Recruiter`. Created and pushed `staging` and `mock` from `main`. Branched `feature/1-architecture` from `mock`.
- 2026-12-18: Added `docs/architecture.md` (system, ingest, search, KB and branch diagrams; MongoDB vs Postgres; speed vs accuracy; indexes; limits; free deploy stack; FR/NFR) and `README.md`.
- 2026-12-18: Added rendered architecture diagram (`docs/media/architecture.png`) to README and architecture doc.
- 2026-12-18: GitHub access fixed (`gh` login + fine-grained token with contents/PR/workflows/admin). Opened PR #1 into `mock`. Protected `main` (PR required, no force-push, no delete).
