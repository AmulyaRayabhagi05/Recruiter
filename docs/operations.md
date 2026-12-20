# Operations: how to tell if it's working

One page. The same answers in every environment.

## Where the logs are
The app writes **JSON lines to stdout**. Nothing goes to files.

| Environment | How to read them |
|---|---|
| Local (Docker) | `docker compose logs -f api` |
| Hugging Face Space | Space page → **Logs** tab |
| Anywhere | Each line is one JSON object, so filter with `jq` or the host's log search |

Every line has `ts`, `level`, `logger`, `msg`, `request_id`. Request lines (`msg: "request"`) add
`method`, `route`, `status`, `latency_ms`.

## Is it up?
- `GET /api/v1/health` returns `{"status": "ok", "version": "...", "env": "..."}` when the process is up.
  The Docker `HEALTHCHECK` uses this one.
- `GET /api/v1/health/ready` returns 200 `{"status": "ready"}` when MongoDB answers a ping, and 502 when it
  doesn't. On the free tier, Atlas can take a few seconds to answer after idling.
- At startup the app creates any missing indexes. If MongoDB is unreachable it still starts and logs
  `indexes.ensure_failed` at ERROR. Fix the connection, then restart or run
  `python -m scripts.create_indexes --allow-cloud`.
- At startup the app also loads the embedding model (~4 s with bge-small, downloaded once).
  If that fails it still starts and logs `embedder.warm_failed` at ERROR; NLP and similar
  searches then try the load again and fail with a 500 (`unhandled_error`) until it works
  (usually no internet for the first download). `EMBED_THREADS` (default 4) sets the model's CPU threads.

## Has something gone wrong?
1. Filter for **`level = ERROR`**. Anything there needs a human:
   - `unhandled_error`: a bug. The line includes the traceback (`exc`).
   - `app_error` with a 5xx `status`: an outside service failed (`code: upstream_error`).
2. `WARNING` means degraded but working.
3. `INFO` is normal traffic. `app_error` at INFO is a client mistake (4xx), not an incident.

## Uploads and the ingest worker
The worker runs inside the API process (turn off with `WORKER_ENABLED=false`). Its log lines:

| `msg` | Level | Meaning |
|---|---|---|
| `worker.started` / `worker.stopped` | INFO | Worker began / ended with the app |
| `ingest.queued`, `ingest.duplicate` | INFO | Upload accepted / same file already uploaded |
| `ingest.done` | INFO | Resume stored (`job_id`, `latency_ms`) |
| `ingest.retry` | WARNING | An outside service failed; job retried in 30 s |
| `ingest.failed` | WARNING (bad file) / ERROR (gave up) | Job ended without a resume. See `code` |
| `worker.loop_error` | ERROR | The worker couldn't reach the database; it keeps trying |

A job's `error_code` (also on `GET /api/v1/ingest-jobs/{id}`):

| Code | Meaning | What to do |
|---|---|---|
| `unsupported_file` | Encrypted, unreadable, too many pages, or a scan with no text | Ask for a text PDF |
| `upstream_error` | LLM or file storage failed 3 times | Check the Groq key and quota, or R2. Upload again |
| `conflict` | The external id was taken while the job waited | Use another external id |
| `too_many_attempts` | The worker died mid-job 3 times | Look for `unhandled_error` / restarts |
| `internal_error` | A bug. Traceback logged with the `job_id` | Fix, then upload again |

Contact details (email, phone, links) are never logged.

## Knowledge base
| `msg` | Level | Meaning |
|---|---|---|
| `kb.built`, `kb.replaced`, `kb.synonyms_written` | INFO | `import_kb` built and stored the KB (counts) |
| `kb.conflict` | WARNING | Two import entries claimed the same word and were kept apart. Expected a few times per O\*NET import; read them if the count jumps |
| `kb.tagged` | INFO | A resume was tagged at ingest (counts of mapped and unmapped skills, never the text) |
| `kb.accepted` | INFO | A term became a skill (`source`: `auto` or `reviewed`) and `retagged` resumes were updated |
| `kb.proposed` | INFO | One `propose_kb` run: how many were auto-accepted, rejected, left pending |
| `kb.bad_proposal` | WARNING | The LLM returned one unusable item; the rest were kept |
| `kb.retag_done` | INFO | Re-tag finished (resumes changed) |
| `llm.completed` / `llm.http_error` | INFO / WARNING | One Groq call and its latency / a failed call (becomes `upstream_error`) |

Review queue: `GET /api/v1/kb/candidates?status=pending`. A term the LLM was not sure about waits
there until someone accepts or rejects it.

## Search
| `msg` | Level | Meaning |
|---|---|---|
| `search.indexes_ensured` | INFO | Startup created or updated the Atlas Search index (`changed`). It builds in the background, so search comes up a few seconds later |
| `search.indexes_unavailable` | WARNING | The database has no Atlas Search (a plain MongoDB). Everything else works; keyword search answers 502 |
| `search.keyword` / `search.nlp` / `search.similar` | INFO | One search: counts of results, skills and words, plus `latency_ms`. The query text is never logged |
| `search.failed` | WARNING | Atlas Search refused or failed (`code`). The request answers 502 `upstream_error` |
| `search.score_drift` | WARNING | The match % shown differs from the engine's score for some results (`results`). Both come from the same clauses, so this means a bug, or data not re-tagged after an upgrade. Run `python -m scripts.import_kb --retag`; if it continues, report it |

If searches return 502 right after a deploy, the index is probably still building. Check it in
Atlas (Search tab) or run `python -m scripts.create_indexes`. NLP search and similar resumes also
need the vector index `resume_vector` (created the same way).

### Vectors (meaning)
| `msg` | Level | Meaning |
|---|---|---|
| `embed.progress` / `embed.done` | INFO | `scripts.embed_resumes` progress: resumes embedded so far, `latency_ms` since start, and the model |
| `resumes.embedded` | INFO | One batch of vectors stored (`count`, `model`) |

If NLP results show `meaning` near 0 for everyone, the stored vectors are probably from another
model (or the offline `hash` fake). Run `python -m scripts.embed_resumes --embedder fastembed`
with the model set in `EMBEDDING_MODEL`. It only redoes vectors made by a different model, and
can be stopped and re-run.

## Tracing one request
Every response carries an `X-Request-ID` header, and every error body includes `request_id`.
Search the logs for that id to see everything that request did. Callers may send their own
`X-Request-ID` (up to 64 printable characters) to tie the logs to their side.

## Config
Environment variables only (see `.env.example`). Change them in the Space's **Settings → Variables
and secrets**, then restart the Space. No config files.
