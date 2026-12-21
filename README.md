# Recruiter: Resume Search Portal

Search about 11k PDF resumes three ways (pick one beside the search box). While you type, the box suggests completions from the skills, job titles and places the resumes actually hold:

- **Keyword**: exact company / title / skill matches, fuzzy text, synonyms, and category browsing with counts. A place typed anywhere ("python austin tx", "remote kubernetes") filters by location, like the Location filter. Keyword results show a match % only when a skill was searched (used at work vs only listed); for a company, word or place everyone listed has it, so there is no %.
- **NLP / intent**: plain language. "senior python engineer in Austin, 5+ years, AWS certified" turns the years, place and certificate into filters; "senior" and the query's meaning (bge-small embeddings) add to the score. A search for **cloud** also finds a resume that only says **AWS**.
- **ID**: open a resume by ID, or find resumes **similar** to it.

Every search can be narrowed with filters (skills, category, years of experience, company, title, location, education, certifications, languages, date). Every result shows an ATS-style **match %** with a breakdown (skills used at work, title, experience, keywords, certifications, requirements; a skill only in the skills list earns nothing). Relevance results are listed highest % first on every page (the search engine computes the %), and `min_match` keeps only strong fits and highlights where it matched, and each resume lists **similar candidates**.

**Bonus:** paste a **job description** to get candidates ranked by match %, with what's missing ("missing: Kubernetes"), and pick them into a shortlist.

> **Live demo:** a free public copy runs on Render from the `mock` branch (see [Deploy](#deploy)).
>
> **Status:** Phase 10 (job-description matching) plus UI polish: type-ahead suggestions, checklist filters, and a phone layout. Every search type is measured on 11,000 resumes and held to latency and relevance targets by the gate ([report](docs/report.md)). The code arrives phase by phase. See [docs/devlog.md](docs/devlog.md).

---

## Architecture

![Architecture](docs/media/architecture.png)

<details><summary>Mermaid source (renders on GitHub)</summary>

```mermaid
flowchart LR
    UI[UI / API client] -->|HTTPS| API

    subgraph Container["Docker container on Render (FastAPI + UI)"]
        API[API /api/v1] --> SRCH[Search service<br/>ID · Keyword · NLP]
        API --> ING[Ingest service]
        API --> KB[Knowledge base]
        SRCH --> EMB[Embedder<br/>in-process]
        WRK[Ingest worker] --> EMB
    end

    subgraph Atlas["MongoDB Atlas (free M0)"]
        RES[(resumes)]
        SK[(skills KB)]
        IDX{{Search + Vector indexes}}
    end

    ING --> FILES[(PDF files<br/>container disk)]
    ING --> WRK
    WRK --> LLM[[Groq LLM: field extraction]]
    API --> LLM
    WRK --> RES
    WRK --> SK
    SRCH --> IDX
    IDX -.-> RES
```

</details>

- **Upload:** the PDF is checked by its bytes, stored (local disk; an R2 adapter exists for later), and queued. A background worker extracts the text, uses an LLM **once** to turn it into structured fields, maps skills onto the knowledge base, embeds it, and saves it.
- **Search:** pure index work (Atlas Search for keywords, Atlas Vector Search for meaning, B-tree indexes for ID and filters). **No LLM in the search path**, which keeps searches around 20–150 ms instead of seconds.

Full design, diagrams, trade-offs and requirements: **[docs/architecture.md](docs/architecture.md)**.

## Main components

| Component | What it does | Code |
|---|---|---|
| Core | Config (env only), JSON logging, error handling (problem+json), request-id middleware | `app/core/` |
| API | Thin FastAPI routers, versioned under `/api/v1` | `app/api/v1/` |
| Ingest service + worker | Upload checks, PDF storage, job queue, extraction, embedding | `app/services/ingest_service.py`, `app/workers/` |
| Knowledge base | Skills, aliases and parents (AWS → Cloud), from a curated core + O\*NET. Tags resumes at ingest, counts unknown terms, grows via LLM proposals. Generates search synonyms | `app/services/kb_*.py`, `app/kb/tech_core.toml` |
| Resume service (ID search) | Get by id or external id, newest-first keyset paging | `app/services/resume_service.py` |
| Search service | Keyword, NLP and similar-resume search on one engine query: KB-aware query reading, phrases read as filters (`query_phrases.py`), meaning from an exact vector search, filters, facets, highlights, match % | `app/services/search_service.py`, `app/services/query_phrases.py`, `app/repositories/search_repository.py` |
| Repositories | The only code that talks to MongoDB | `app/repositories/` |
| Indexes | Every index, defined once, created at startup | `app/repositories/indexes.py` |
| Adapters | Outside services behind interfaces: file store (local / R2), extractor and job-description reader (rules / Groq LLM), embedder (hash / fastembed) | `app/adapters/`, `app/interfaces/` |
| Suggestions | Type-ahead for the search box: the commonest skills, current titles and locations, read once and cached for 10 minutes | `app/services/suggest_service.py` |
| Limits | Every cap (page size, upload size, bulk count, retries) | `app/core/limits.py` |

*(Paths are filled in as each phase lands.)*

## Tech stack

| Layer | Technology | Why |
|---|---|---|
| API | Python 3.12, FastAPI, Pydantic | Async, typed, auto OpenAPI docs |
| Database + search | MongoDB Atlas (Atlas Search, Vector Search) | One system for documents, BM25, synonyms and vectors. Free M0 tier |
| Embeddings | fastembed (ONNX, bge-small) | Runs in-process: fast, free, small image |
| LLM | Groq free tier | Reads job descriptions and extracts resume fields at ingest. Never per search result; rules + KB take over when it isn't set |
| UI | React 19 + Vite + TypeScript | Served by the API from `web/dist`; works on phones |
| File storage | Container disk; PDFs unpacked at build from a public Hugging Face dataset | Free, no bucket account. The R2 adapter is kept for uploads at scale |
| Hosting | Docker on Render (free web service, `render.yaml`, branch `mock`) | $0, deploys on every push to `mock`. 512 MB / 0.1 CPU and sleeps after 15 idle min (first visit ~1–2 min) |
| CI | GitHub Actions | Lint, types, tests, coverage, compat gate on every PR |

## Branches

`feature/*` → `mock` (everything outside faked) → `staging` (real services) → `main` (production).

## API (so far)

| Method | Path | What |
|---|---|---|
| POST | `/api/v1/resumes` | Upload one PDF (`file`, optional `external_id`). 202 with a job; 200 if the same file was already uploaded. 413 over 10 MB, 415 not a PDF, 409 external id in use |
| POST | `/api/v1/resumes/bulk` | Upload up to 50 PDFs (`files`). One bad file rejects the request |
| GET | `/api/v1/ingest-jobs/{id}` | Job status: `queued` · `processing` · `done` (with `resume_id`) · `failed` (with `error_code`) |
| GET | `/api/v1/resumes/{id}` | One resume by id (24-char hex). 404 if missing, 422 if malformed |
| GET | `/api/v1/resumes/{id}/file` | The original PDF |
| GET | `/api/v1/resumes/by-external-id/{external_id}` | One resume by your own reference |
| GET | `/api/v1/resumes?limit=20&cursor=…` | Newest first. `limit` ≤ 100. Follow `next_cursor` for the next page |
| POST | `/api/v1/search/keyword` | Keyword search. Body: `q`, `filters` (skills, categories, companies, titles, locations, certifications, languages, min/max years), `sort` (`relevance`·`newest`·`experience`), `limit`, `cursor`. Each result: summary card, match % with matched/missing terms, highlights. First page: `total` and facet counts |
| GET | `/api/v1/search/suggest?q=dat` | Search-box completions from the resumes' skills, current titles and locations, commonest first (up to 8): `text` (the whole query, completed), `kind`, `count` |
| POST | `/api/v1/search/nlp` | Plain-language search, same body and page as keyword. `understood` shows the years, places, certificates and seniority read from `q`; results add a `meaning` part (15 of 100) |
| POST | `/api/v1/resumes/{id}/similar` | Resumes like this one (5 by default): skills used at work, years, current title, meaning. Optional body: `filters`, `limit`, `cursor`, `min_match`. Never the resume itself |
| POST | `/api/v1/jobs/read` | Requirements read from a pasted job description (`text`): title, years, required skills, nice-to-haves, locations, certifications. The LLM reads it when configured, else rules + the KB; `read_by` says which |
| POST | `/api/v1/jobs/match` | Resumes ranked against `requirements` (as read and edited), same page as search. Nice-to-haves add a smaller bonus and are never missing; places and certifications filter; years and the title only score |
| POST / GET | `/api/v1/jobs` | Save a job (`title`, `text`, `requirements`) / list saved jobs, recently changed first |
| GET / PATCH / DELETE | `/api/v1/jobs/{id}` | One job with its shortlist / change its title, text or requirements / delete it |
| PUT / DELETE | `/api/v1/jobs/{id}/shortlist/{resume_id}` | Shortlist a person with an optional `note` (PUT again to change it) / take them off. At most 200 per job |
| GET | `/api/v1/kb/resolve?term=k8s` | The skill a word means (with aliases, parents, ancestors), 404 if unknown |
| GET | `/api/v1/kb/skills/{id}` | One skill. A deprecated id resolves to its replacement |
| GET | `/api/v1/kb/candidates?status=pending` | Unknown terms waiting for review, most seen first |
| POST | `/api/v1/kb/candidates/{term}/accept` | Add the term as a skill (optional body: `name`, `parents`, `aliases`) and re-tag affected resumes |
| POST | `/api/v1/kb/candidates/{term}/reject` | Not a skill; stop proposing it |
| GET | `/api/v1/health` | Liveness |
| GET | `/api/v1/health/ready` | 200 when MongoDB answers, 502 otherwise |

A search result is a snippet view: the matched lines (highlights) and the key facts. The full
resume is `GET /api/v1/resumes/{id}`.

Upload and KB-review routes need the `X-API-Key` header when `API_KEY` is set (always in staging and production).
Job routes don't, because the browser UI saves jobs and shortlists (see decision 010).
Errors are always `application/problem+json` with a stable `code`. Full docs at `/docs` when running.

```bash
curl -F "file=@cv.pdf" -F "external_id=HR-42" http://localhost:8000/api/v1/resumes
curl http://localhost:8000/api/v1/ingest-jobs/<job id>      # until status is "done"
curl -X POST http://localhost:8000/api/v1/search/keyword -H "Content-Type: application/json" \
  -d '{"q": "k8s python", "filters": {"categories": ["cloud"], "min_years": 3}}'
curl -X POST http://localhost:8000/api/v1/search/nlp -H "Content-Type: application/json" \
  -d '{"q": "senior python engineer in Austin, 5+ years"}'
curl -X POST http://localhost:8000/api/v1/resumes/<id>/similar
```

## How to run

**Requirements:** Docker Desktop. For development without Docker: Python 3.12 and Node 22.

### With Docker (API + local Atlas, no cloud account needed)
```bash
docker compose up --build
# Recruiter UI: http://localhost:8000/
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

### The recruiter UI (`web/`, React + Vite)
```bash
cd web
npm ci
npm run dev        # http://localhost:5173, calls the API on :8000 through a proxy
npm run build      # web/dist, which the API then serves at http://localhost:8000/
npm run coverage   # tests (also part of python -m scripts.check)
```
Three parts: **Search** (natural language, keywords or resume ID, with type-ahead
suggestions from the portal; checklist filters with counts, where only filters
with values appear and the ticked ones show as chips below; results with match % and a side panel
for the selected resume, full screen on phones; numbered pages with Previous / Next), **Resume** (`/resumes/<id>`: the full
profile, match breakdown and the 5 most similar candidates) and **Jobs** (`/jobs`: paste a
job description, check and edit the requirements read from it as chips, see candidates
ranked by match %, and shortlist them with notes). Choices: decisions 009 and 010.

### Load the resume set (main way resumes get in)
The resumes are a preloaded set: a folder of PDFs. Each file name becomes the resume's unique id
(`10554236.pdf` → `10554236`). Subfolders are included, and reloading the folder skips anything
already loaded.
```bash
docker compose up -d mongo
python -m scripts.load_resumes --dir path/to/resumes --uri "mongodb://localhost:27017/?directConnection=true"
python -m scripts.load_resumes --dir path/to/resumes --queue-only   # only queue; the running app processes
```
It runs the same pipeline as uploads, with the extractor set in `.env`. With Groq that's about
2 s per resume (paced for the free tier), so a large set takes hours and may hit Groq's daily
limit. Rerun the command to continue where it stopped. `EXTRACTOR=heuristic` is instant but less complete.

### Knowledge base
```bash
python -m scripts.import_kb --retag                 # curated core + O*NET 31.1 (downloaded), re-tag every resume (also computes skill evidence and titles by recency for match %)
python -m scripts.import_kb --core-only             # offline: curated core only
python -m scripts.propose_kb --limit 100            # LLM proposals for the most-seen unknown terms
```
Importing again is safe: learned skills (accepted or auto) are kept, and ids are never deleted, only
deprecated. To add or fix a skill or category, edit [`app/kb/tech_core.toml`](app/kb/tech_core.toml)
and re-import. `propose_kb` also runs weekly in GitHub Actions once the `KB_PROPOSE_ENABLED` variable
is set. Details and choices are in [decision 005](docs/decisions/005-knowledge-base.md).

### Sample data and indexes
```bash
docker compose up -d mongo                                   # local Atlas
python -m scripts.seed_resumes --count 11000 --uri "mongodb://localhost:27017/?directConnection=true"
python -m scripts.index_benchmark                            # with vs without each index -> docs/indexing.md
python -m scripts.search_benchmark                           # keyword search with vs without Atlas Search
python -m scripts.create_indexes                             # (the app also does this at startup)
python -m scripts.embed_resumes --embedder fastembed --parallel 4   # vectors for resumes missing one (or from another model)
python -m scripts.relevance_eval --db recruiter_eval --embedder fastembed  # precision@10 -> docs/relevance.md
python -m scripts.benchmark --db recruiter_eval --embedder fastembed       # p50/p95 per search type, via the API
python -m scripts.tune_pool --db recruiter_eval --embedder fastembed       # meaning pool size vs precision and speed
```
`relevance_eval` and `benchmark` write `docs/eval/results.json`, which the gate checks: rerun
both after any change to search, on the 11k set with real vectors (the gate reads the last
measurement rather than measuring, because CI has neither).
NLP search and similar resumes need every resume embedded by the model the app queries with
(`EMBEDDER=fastembed` in production; `hash` is an offline fake with no meaning). Uploads are
embedded at ingest; `embed_resumes` fills in the rest and can be stopped and re-run.
Scripts refuse an Atlas cloud URI unless you pass `--allow-cloud`. The benchmark never runs against the cloud.

### Tests and the quality gate
```bash
docker compose up -d mongo         # integration tests need local Atlas (Atlas Search included)
# If a MongoDB service already holds port 27017, run Atlas Local on another port:
#   MONGO_PORT=27018 docker compose up -d mongo
#   export TEST_MONGODB_URI="mongodb://localhost:27018/?directConnection=true"
python -m scripts.check            # lint, format, types, tests + coverage, complexity, duplication,
                                   # and the measured latency (p95) and relevance (precision@10)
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
| `API_KEY` | unset | required as `X-API-Key` on uploads when set |
| `FILE_STORE` | `local` | `local` (disk, `FILE_STORE_DIR`) or `r2` (+ `R2_*` settings) |
| `EXTRACTOR` | `heuristic` | `heuristic` (rules, offline) or `groq` (+ `GROQ_API_KEY`) |
| `EMBEDDER` | `hash` | `hash` (fake, offline) or `fastembed` (real, bge-small) |
| `EMBED_THREADS` | `4` | CPU threads for the embedding model (capped at the machine's cores) |
| `WORKER_ENABLED` | `true` | run the ingest worker in the API process |

### Deploy
**What runs today (free public demo):** [Render](https://render.com) builds the Dockerfile from
the `mock` branch using the Blueprint in [`render.yaml`](render.yaml), and redeploys on every push to `mock`.
- **Database:** MongoDB Atlas free M0 cluster, database `recruiter` (a copy of the 11k eval set with vectors and the KB). `MONGODB_URI` is set in the Render dashboard, not in the repo.
- **PDFs:** downloaded at image build from a public Hugging Face *dataset* (`DEMO_FILES_URL`) and served from the container's disk.
- **Embedding model:** bge-small is baked into the image, so a cold start doesn't download it.
- **LLM:** Groq (`GROQ_API_KEY` in the dashboard) reads job descriptions.
- **Limits:** the free plan sleeps after 15 idle minutes; the first visit after that takes ~1–2 min, then searches take 1–4 s. Uploads are off (`WORKER_ENABLED=false`). Why Render and not Hugging Face Spaces or Cloudflare: [decision 011](docs/decisions/011-free-public-demo.md).

The GitHub Actions workflow ([`.github/workflows/deploy.yml`](.github/workflows/deploy.yml)) for
`staging`/`main` is kept for a later paid host.

## Data sources

This product includes information from the [O\*NET 31.1 Database](https://www.onetcenter.org/database.html)
by the U.S. Department of Labor, Employment and Training Administration (USDOL/ETA), used under the
[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) licence. USDOL/ETA has not approved,
endorsed or tested these modifications.

## UI / UX

Screenshots and short walkthrough recordings are added in the UI phase (`docs/media/`).

## Docs

- [Architecture](docs/architecture.md)
- [Indexing: indexes, lessons, with-vs-without timings](docs/indexing.md)
- [Search relevance: precision@10 and the spot-check sheet](docs/relevance.md)
- [Phase 8 report: latency, relevance, tuning and limits at 11k resumes](docs/report.md)
- [Operations: logs, health, errors](docs/operations.md)
- [Decisions](docs/decisions/)
- [Coding guide (for contributors and Claude)](.claude/skills/portal-coding/SKILL.md)
- [Dev log](docs/devlog.md)
