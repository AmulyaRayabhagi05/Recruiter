# 004: Ingest pipeline (uploads → stored, searchable resumes)

**Status:** accepted (2026-12-19)

## Flow
```
POST /resumes ─► check size + %PDF- bytes ─► sha256 dedupe ─► FileStore.put ─► ingest_jobs (queued) ─► 202
                                                                                   │
worker (asyncio task in the API container) ◄───────── claim (atomic) ◄────────────┘
  PDF ─► text (pypdf) ─► contact (rules) ─► redact ─► sections ─► Extractor ─► Embedder ─► resumes
```

| Choice | Picked | Over | Why / trade-off |
|---|---|---|---|
| PDF text | **pypdf** | PyMuPDF | BSD licence (PyMuPDF is AGPL), pure Python, no system libs. Slightly worse on complex layouts; scanned PDFs (no text layer) are rejected with `unsupported_file`, since OCR is out of scope |
| File type check | `%PDF-` in the first 1 KB | python-magic / extension / Content-Type | One rule covers what we accept, no native lib (libmagic is painful on Windows). The client's name and Content-Type are never trusted |
| Contact details | **Regex, then redacted** before the extractor | Letting the LLM read them | PII never leaves the container, never logged, never embedded. Regex is more reliable than a model for emails and phones anyway |
| Fields | `Extractor` interface: **Groq LLM** in staging/prod, **rules** offline | One or the other | The LLM handles free-form resumes; rules keep local/mock/tests free and deterministic |
| Queue | **`ingest_jobs` collection** + in-process worker | Redis / Celery / a second service | $0 and one container. Atomic `find_one_and_update` claiming means more workers can be added later. A lock (`available_at`) lets a crashed job be picked up again |
| Failures | `UpstreamError` → retry (30 s, max 3 attempts); bad file → `failed` with a stable `error_code` | Retry everything | Retrying a bad PDF never helps; retrying a rate-limited LLM usually does |
| Dedupe | sha256 of the bytes, on jobs (not failed ones) | Filename | The same file renamed is still the same file. A failed upload can be retried |
| Files | `FileStore`: **local disk** offline, **Cloudflare R2** in the cloud, key `resumes/<sha256>.pdf` | GridFS / storing in Mongo | Keeps PDFs out of the 512 MB Atlas M0 limit. R2 has 10 GB free and no egress fees |
| Embedding | `Embedder`: **fastembed bge-small** (384-d) in the cloud, **hash** fake offline | Hosted embedding API | In-process: no network hop, free, text stays in the container. Stored on the resume, never returned by the API |

## Limits
`app/core/limits.py`: 10 MB per file, 50 files per bulk request, 10 PDF pages, 20k characters to the
LLM, 200-character filenames, 3 attempts, 300 s job lock.

## Preloaded set
The task-giver confirmed the resumes are a **preloaded set loaded by a script**, and the upload API is
secondary. `scripts/load_resumes.py` feeds a folder of PDFs through the same `IngestService` and
`IngestWorker` (not a separate fast path), so a loaded resume and an uploaded one are built identically.
The **file name is the resume's unique id** (`external_id`), which makes reloading safe: same id or
same bytes means "already loaded".

## Consequences
- An upload returns in milliseconds; the resume appears once the worker finishes. Poll `GET /ingest-jobs/{id}`.
- Resume documents moved to `schema_version` 2 (contact, certifications, projects, languages, sections,
  file). v1 documents are upgraded on read.
