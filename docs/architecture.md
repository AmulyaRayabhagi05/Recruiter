# Architecture

Resume search portal: about 10–11k PDF resumes, searched by **keyword**, **NLP / intent**, and **ID**, all with filters.
Stack: Python 3.12 + FastAPI, MongoDB Atlas (data + Atlas Search + Vector Search), one Docker container.

> Status: Phase 1 (design). Latency figures below are **typical values for this setup, not yet measured**.
> Phase 8 replaces them with p50/p95 numbers from `scripts/benchmark.py`.
> NLP details are provisional until the Phase 7 checkpoint.

---

## 1. System overview

![Architecture](media/architecture.png)

*Image source: [media/architecture.mmd](media/architecture.mmd). Detailed flow below.*

```mermaid
flowchart LR
    subgraph Client
        UI[UI / API client]
    end

    subgraph Container["Docker container (FastAPI app)"]
        direction TB
        API[API layer<br/>app/api/v1]
        ING[Ingest service]
        SRCH[Search service<br/>ID · Keyword · NLP]
        KB[Knowledge-base service]
        EMB[Embedder<br/>fastembed bge-small, in-process]
        CACHE[(TTL cache<br/>in-process)]
        WRK[Ingest worker<br/>background task]
    end

    subgraph Atlas["MongoDB Atlas"]
        direction TB
        RES[(resumes)]
        SK[(skills = knowledge base)]
        SYN[(synonyms)]
        JOBS[(jobs queue)]
        CAND[(kb_candidates)]
        IDX{{Atlas Search index<br/>+ Vector index}}
    end

    R2[(PDF files<br/>container disk)]
    LLM[[LLM API<br/>Groq / Gemini free tier]]
    CRON[[GitHub Actions cron<br/>KB growth job]]

    UI -->|HTTPS| API
    API --> ING
    API --> SRCH
    API --> KB
    ING -->|store PDF| R2
    ING -->|enqueue| JOBS
    WRK -->|poll| JOBS
    WRK -->|extract fields| LLM
    WRK --> EMB
    WRK -->|normalize skills| SK
    WRK -->|upsert| RES
    WRK -->|unknown skills| CAND
    SRCH --> CACHE
    SRCH --> EMB
    SRCH --> IDX
    IDX -.indexes.-> RES
    SK -->|generate| SYN
    SYN -.used by.-> IDX
    CRON -->|propose mappings| CAND
    CRON --> LLM
```

**Key point:** the LLM appears **only on the ingest side**. No search request waits on an LLM.

---

## 2. Ingest flow (upload → searchable)

```mermaid
sequenceDiagram
    autonumber
    participant C as Client
    participant A as API (ingest router)
    participant S as Ingest service
    participant R2 as R2 (PDFs)
    participant J as jobs collection
    participant W as Worker
    participant L as LLM extractor
    participant K as Knowledge base
    participant E as Embedder
    participant M as resumes collection

    C->>A: POST /api/v1/resumes (PDF)
    A->>S: validate
    S->>S: magic bytes = %PDF- and size ≤ 10 MB?
    alt not a PDF / too big
        S-->>C: 415 / 413 problem+json
    end
    S->>R2: put file
    S->>J: insert job (status=queued)
    S-->>C: 202 Accepted {job_id}
    W->>J: claim next queued job
    W->>W: extract text (PyMuPDF)
    W->>L: text → structured fields (name, jobs, skills, years…)
    W->>K: normalize skills → canonical ids + ancestors
    W->>E: embed resume summary (384-dim)
    W->>M: upsert resume (schema_version, skills, skill_categories, embedding)
    W->>J: status=done
    Note over M: Atlas Search / Vector index sync ~1 s later
```

The client gets an answer in milliseconds (`202`). The slow work (LLM, about 1–5 s per resume) happens in the background.

---

## 3. Search flows

```mermaid
flowchart TB
    Q[search request] --> T{search type}

    T -->|id| ID[_id / external_id index lookup]
    T -->|similar| SIM[load the resume: used skills, years, title, stored vector]
    T -->|keyword| KW[KB reads skills in the query]
    T -->|nlp| P[read phrases: years, places, certs → filters<br/>seniority → scored band<br/>then KB reads skills]
    P --> E[embed the rest of the query in-process<br/>bge-small, cached]
    E --> V[$vectorSearch exact: 300 closest<br/>within id/years filters]
    SIM --> V
    V --> M[closeness levels → constant-score in _id clauses<br/>meaning = 15 of 100]
    KW --> S
    M --> S[Atlas Search compound<br/>filter: filters + matches the query<br/>should: match-% clauses, engine sums the %<br/>+ $searchMeta facets · page check: highlights, explained %]

    ID --> OUT[results + match % breakdown]
    S --> OUT
    F[[filters: skills, category, years,<br/>company, title, location, certs, languages]] -.filter.-> S
    F -.pre-filter.-> V
```

| Type | How | Typical latency (est.) |
|---|---|---|
| ID | `_id` / `external_id` B-tree lookup | 2–10 ms DB, ~20 ms end-to-end |
| Similar | stored vector → exact `$vectorSearch` → match-% `$search` | measured p95 170 ms |
| Keyword | Atlas Search, the engine sums the match % | measured p95 37–152 ms |
| NLP | phrases + embed (cached) + exact vector pool + match-% `$search` | measured p95 161–202 ms, +~50 ms for a new query's embedding |

Built differently from the first plan: no rank fusion (RRF) and no reranker. Meaning is one
part of the match % that the engine sums, so order stays % order on every page
([decision 007](decisions/007-nlp-search.md)).

---

## 4. Knowledge base: how "aws" finds "cloud"

```mermaid
flowchart LR
    AWS[AWS<br/>aliases: amazon web services] -->|parent| CLOUD[Cloud]
    GCP[GCP] -->|parent| CLOUD
    AZ[Azure] -->|parent| CLOUD
    CLOUD -->|parent| INFRA[Infrastructure]
    EC2[EC2] -->|parent| AWS
    S3[S3] -->|parent| AWS
```

- **At ingest:** a resume listing "Amazon Web Services" and "EC2" is stored with
  `skills: [aws, ec2]` and `skill_categories: [aws, cloud, infrastructure]` (the ancestors are precomputed).
- **At search:** "cloud" becomes a plain indexed match on `skill_categories`, so it hits that resume **with no graph walk at query time**.
  We chose precomputing over `$graphLookup` because reads happen far more often than KB edits. The cost: when the hierarchy changes, the affected resumes are re-tagged in the background.
- **Where it comes from:** seeded from open taxonomies (O\*NET, ESCO, Stack Overflow tag synonyms), then grown from the resumes themselves. Unknown skills go into `kb_candidates`, an LLM proposes mappings, and they are auto-accepted or reviewed. Details are settled at the Phase 5 checkpoint.

---

## 5. Is this the better fit, and why? (faster, more accurate, or both)

### MongoDB Atlas vs Postgres + pgvector

| | MongoDB Atlas (chosen) | Postgres + pgvector |
|---|---|---|
| Resume shape (nested jobs/education/skills) | ✅ native documents | tables or JSONB |
| Keyword search | ✅ Lucene BM25, fuzzy, facets, autocomplete | tsvector, fuzzy/facets by hand |
| Synonyms (aws ↔ amazon web services) | ✅ native synonym collections fed from the KB | hand-built query expansion |
| Vector search | ✅ `$vectorSearch` HNSW + pre-filters | ✅ pgvector HNSW |
| Hybrid ranking | ✅ RRF in one pipeline / app code | manual SQL |
| Freshness | ⚠️ search index ~1 s behind writes | ✅ immediate |
| Hierarchy | ⚠️ precompute (chosen) or `$graphLookup` | ✅ recursive CTE |
| Free hosting | ✅ M0 includes Search + Vector | needs a separate host |
| Lock-in | ⚠️ search features are Atlas-specific | ✅ portable |

**Verdict:** Atlas is the better fit for **this** project. It gives better keyword accuracy (synonyms, fuzzy matching and facets work out of the box), the same vector speed, and one free system to run. Postgres would only win if the app became heavily relational (applications, billing, permissions).

### Where it is faster and where it is more accurate

| Design choice | Faster? | More accurate? | Why |
|---|---|---|---|
| LLM at ingest only, never at search | ✅✅ (10–100× faster) | ✅ | Structured fields extracted once. An LLM in the query path costs 0.4–15 s |
| Precomputed skill ancestors | ✅ | ✅ | "cloud" → AWS is an index hit, not a graph walk |
| Embedding model in-process (vs hosted API) | ✅ saves 80–300 ms | ⚠️ slightly lower than the best API models | No network hop. Free |
| Hybrid keyword + vector (vs vector only) | ⚠️ +20–50 ms | ✅✅ | Exact company/skill hits + intent. Vector-only misses exact names |
| Filters as **pre**-filters in the search stage | ✅ | ✅ | No over-fetch-then-drop. Top-k stays full |
| Rerank top 50 (toggle) | ❌ +50–200 ms | ✅ best ranking gain | Not built (Phase 7): order must equal the match %, and a reranker's order wouldn't |
| TTL cache | ✅ 1–5 ms on repeats | – | Same query twice → no DB work |
| Exact vector search (vs HNSW `numCandidates`) | ✅ 28–45 ms at 11k | ✅ true nearest | Approximate search wasn't faster at 11k. Switch past ~100k resumes |

### Latency budget (estimated)

```
ID lookup          ▏ ~20 ms
Keyword            ▎ ~50 ms
NLP (measured p95) ▊ ~200 ms
LLM query rewrite  ████████ ~1,000 ms
LLM ranks results  ████████████████████████████████████████ ~8,000 ms
```

**Where we save:** both speed and accuracy improve by moving expensive understanding (LLM extraction, KB expansion) to **ingest time**, and keeping **search time** on indexes plus a small in-process model.

---

## 6. Indexes

| Index | Type | Fields | Serves |
|---|---|---|---|
| `_id` | B-tree (default) | `_id` | ID lookup, similar |
| `ix_resume_external` | unique B-tree | `external_id` | ID by your own reference |
| `ix_filters` | compound B-tree (ESR) | `skill_categories`, `location`, `updated_at`, `years_experience` | filtered lists + sort |
| `ix_company` | multikey B-tree | `jobs.company` | exact company |
| `ix_jobs_status` | compound | `status`, `created_at` | ingest queue polling |
| `ix_kb_alias` | multikey B-tree | `aliases` (skills) | KB lookup at ingest |
| `resume_search` | Atlas Search (Lucene) | text, skills, categories, filter fields | keyword, facets |
| `resume_vector` | Atlas Vector Search (exact, 384-d cosine) | `embedding` + filter fields | NLP, similar |

Rules: the index definitions live in code (`scripts/create_indexes.py`). A test fails if any repository query does a `COLLSCAN`. There is one search index and one vector index to stay inside the M0 limits. `docs/indexing.md` (Phase 3+) records with-vs-without timings.

## 7. Limits

| Limit | Value | Why |
|---|---|---|
| Upload size | 10 MB | Resumes are rarely > 2 MB. Protects memory |
| Bulk upload | 50 files / request | Keeps requests short. The queue handles the rest |
| Page size | ≤ 100 | Bounded response time |
| Meaning pool | 300 closest resumes | Tuned in Phase 8: same precision as 500, faster, and far under Atlas Search's 1,024 clauses per query |
| LLM calls | paced to the free-tier rate limit | Bulk ingest of 11k is spread over time |
| Atlas M0 storage | 512 MB | 11k resumes ≈ 70–110 MB. PDFs live in R2 |

---

## 8. Branches and environments

```mermaid
flowchart LR
    F[feature/N-name] -->|PR + CI gate| M[mock<br/>all outside services faked]
    M -->|promote| S[staging<br/>real services, private Space]
    S -->|release| P[main = production<br/>public Space]
```

| Branch | Runs | Deploys to |
|---|---|---|
| `feature/*` | unit tests with fakes | CI only |
| `mock` | full app, fake LLM/embedder/storage, atlas-local | CI, and the free public demo on Render |
| `staging` | real Atlas, real embedder/LLM | later (a paid host) |
| `main` | production | later (a paid host) |

## 9. Deployment (free stack, what runs today)

| Piece | Service | Free limit |
|---|---|---|
| API + UI container | Render free web service (Docker, `render.yaml`, branch `mock`) | 512 MB, 0.1 CPU. Sleeps after 15 idle min; ~1–2 min to wake |
| DB + search + vectors | MongoDB Atlas M0, database `recruiter` | 512 MB |
| PDFs | Container disk, unpacked at build from a public Hugging Face dataset | free (the R2 adapter stays for uploads at scale) |
| Query embeddings | fastembed (ONNX, bge-small) baked into the image | free |
| Job descriptions / ingest extraction | Groq free tier | rate-limited |
| CI | GitHub Actions | free minutes |

Hugging Face Docker Spaces (the first plan, decision 002) now need a paid plan, and Cloudflare Workers can't run this Python app with a model. Render runs the same Docker image for $0 (decision 011). The image can move to Cloud Run or a paid host later with no code change.

---

## 10. Requirements

### Functional
- Upload PDF resumes (single and bulk ≤ 50), checked by magic bytes, parsed in the background, job status endpoint.
- Store and download the original PDF.
- **Resume sections:** contact (email, phone, links), experience, education, skills, **certifications**, **projects**, **languages spoken**, and the **raw text of each section** (for highlights).
- **ID search:** by `_id` / `external_id`. **Similar resumes** for any resume (excluding itself, filterable).
- **Keyword search:** exact company/title/skill, fuzzy text, synonyms, category facets.
- **NLP search:** intent via KB expansion + embeddings (hybrid).
- **Filters:** skills (must / nice-to-have), category, years of experience, current/past company, title, location/remote, education level, degree field, certifications, languages, updated date.
- Sorting (relevance / recency / experience) and pagination.
- **Match % on every result** (0–100) with a breakdown (skill coverage, semantic similarity, constraints) plus matched and missing items, e.g. "AWS → Cloud".
- **Highlights:** which section matched and the matching words.
- **Bonus: job-description matching.** Paste a JD → requirements extracted → candidates ranked by match % with gaps ("missing: Kubernetes") → selected into a saved shortlist.
- Knowledge-base admin: add/edit skills, aliases and parents. Review LLM proposals. Re-tag.
- Re-index and delete a resume.

### Non-functional
| Area | Target |
|---|---|
| Latency (p95, no LLM) | ID < 50 ms · keyword < 150 ms · NLP < 300 ms |
| Ingest | async, < 30 s per resume under normal load |
| Relevance | precision@10 ≥ 0.8 on a labelled query set |
| Scale | 11k resumes now, design headroom to about 1M (bigger Atlas tier, same code) |
| Security | no secrets in git, magic-byte checks on uploads, auth on write/admin routes, TLS, no PII in logs |
| Privacy | resume text sent only to the chosen extraction LLM, with email and phone redacted first. Contact details never logged or embedded |
| Availability | stateless container. Cold start after idle is accepted on the free tier |
| Observability | JSON logs to stdout with `request_id` and `latency_ms`. One place to look (`docs/operations.md`) |
| Maintainability | consistent layout, exceptions + one error handler, env-only config, coverage ≥ 85% |
| Compatibility | `/api/v1` is additive only. `schema_version` on documents. OpenAPI snapshot test |
| Cost | $0/month |
