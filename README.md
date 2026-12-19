# Recruiter: Resume Search Portal

Search about 11k PDF resumes three ways:

- **Keyword**: exact company / title / skill matches, fuzzy text, synonyms, and category browsing with counts.
- **NLP / intent**: understands meaning, so a search for **cloud** also finds a resume that only says **AWS**.
- **ID**: open a resume by ID, or find resumes **similar** to it.

Every search can be narrowed with filters (skills, category, years of experience, company, title, location, education, date).

> **Status:** Phase 2 (foundation: app skeleton, quality gate, Docker, CI). The code arrives phase by phase. See [docs/devlog.md](docs/devlog.md).

---

## Architecture

![Architecture](docs/media/architecture.png)

<details><summary>Mermaid source (renders on GitHub)</summary>

```mermaid
flowchart LR
    UI[UI / API client] -->|HTTPS| API

    subgraph Container["Docker container (FastAPI)"]
        API[API /api/v1] --> SRCH[Search service<br/>ID · Keyword · NLP]
        API --> ING[Ingest service]
        API --> KB[Knowledge base]
        SRCH --> EMB[Embedder<br/>in-process]
        WRK[Ingest worker] --> EMB
    end

    subgraph Atlas["MongoDB Atlas"]
        RES[(resumes)]
        SK[(skills KB)]
        IDX{{Search + Vector indexes}}
    end

    ING --> R2[(Cloudflare R2<br/>PDFs)]
    ING --> WRK
    WRK --> LLM[[LLM: field extraction]]
    WRK --> RES
    WRK --> SK
    SRCH --> IDX
    IDX -.-> RES
```

</details>

- **Upload:** the PDF is checked by its bytes, stored in R2, and queued. A background worker extracts the text, uses an LLM **once** to turn it into structured fields, maps skills onto the knowledge base, embeds it, and saves it.
- **Search:** pure index work (Atlas Search for keywords, Atlas Vector Search for meaning, B-tree indexes for ID and filters). **No LLM in the search path**, which keeps searches around 20–150 ms instead of seconds.

Full design, diagrams, trade-offs and requirements: **[docs/architecture.md](docs/architecture.md)**.

## Main components

| Component | What it does | Code |
|---|---|---|
| Core | Config (env only), JSON logging, error handling (problem+json), request-id middleware | `app/core/` |
| API | Thin FastAPI routers, versioned under `/api/v1` | `app/api/v1/` |
| Ingest service + worker | Upload checks, PDF storage, job queue, extraction, embedding | `app/services/ingest_service.py`, `app/workers/` |
| Knowledge base | Skills, aliases and parents (AWS → Cloud → Infrastructure). Generates search synonyms | `app/services/kb_service.py` |
| Search service | ID, keyword, NLP (hybrid) search + filters | `app/services/search_service.py` |
| Repositories | The only code that talks to MongoDB | `app/repositories/` |
| Indexes | B-tree, Atlas Search and Vector index definitions | `scripts/create_indexes.py` |

*(Paths are filled in as each phase lands.)*

## Tech stack

| Layer | Technology | Why |
|---|---|---|
| API | Python 3.12, FastAPI, Pydantic | Async, typed, auto OpenAPI docs |
| Database + search | MongoDB Atlas (Atlas Search, Vector Search) | One system for documents, BM25, synonyms and vectors. Free M0 tier |
| Embeddings | fastembed (ONNX, bge-small) | Runs in-process: fast, free, small image |
| Field extraction | LLM via free tier (Groq / Gemini) | Used at ingest only |
| File storage | Cloudflare R2 | 10 GB free, no egress fees |
| Hosting | Docker on Hugging Face Spaces | Free, 16 GB RAM for the model |
| CI | GitHub Actions | Lint, types, tests, coverage, compat gate on every PR |

## Branches

`feature/*` → `mock` (everything outside faked) → `staging` (real services) → `main` (production).

## How to run

**Requirements:** Docker Desktop. For development without Docker: Python 3.12.

### With Docker (API + local Atlas, no cloud account needed)
```bash
docker compose up --build
# API docs:  http://localhost:8000/docs
# Health:    http://localhost:8000/api/v1/health
```
Compose points the API at the local Atlas container, never at the cloud cluster.

### Without Docker (development)
```bash
python -m venv .venv
.venv\Scripts\activate            # Windows  (macOS/Linux: source .venv/bin/activate)
pip install -e ".[dev]"
cp .env.example .env               # fill in MONGODB_URI
uvicorn app.main:app --reload      # http://localhost:8000/docs
```

### Tests and the quality gate
```bash
python -m scripts.check            # lint, format, types, tests + coverage, complexity, duplication
python -m pytest                   # tests only
python -m scripts.export_openapi   # refresh the API contract snapshot after an additive change
```
CI runs `python -m scripts.check` on every PR. See [`.github/workflows/ci.yml`](.github/workflows/ci.yml).

### Configuration
Environment variables only. The full list is in [`.env.example`](.env.example).

| Variable | Default | Purpose |
|---|---|---|
| `APP_ENV` | `local` | `local` · `mock` · `staging` · `production` |
| `LOG_LEVEL` | `INFO` | log level |
| `MONGODB_URI` | local Atlas | connection string (secret) |
| `MONGODB_DB` | `recruiter` | database name |

### Deploy
Manual only: GitHub → **Actions → deploy → Run workflow** (staging from `staging`, production from `main`).
The one-time setup is in [`.github/workflows/deploy.yml`](.github/workflows/deploy.yml).

## UI / UX

Screenshots and short walkthrough recordings are added in the UI phase (`docs/media/`).

## Docs

- [Architecture](docs/architecture.md)
- [Operations: logs, health, errors](docs/operations.md)
- [Decisions](docs/decisions/)
- [Coding guide (for contributors and Claude)](.claude/skills/portal-coding/SKILL.md)
- [Dev log](docs/devlog.md)
