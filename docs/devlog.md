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

## Phase 3: Resumes + ID search (`feature/3-id-search`)

- 2026-12-18: Phase 2 approved. PR #2 merged into `mock`. Branched `feature/3-id-search`.
- 2026-12-18: Resume models (`schema_version` 1), `ResumeRepository` protocol, Mongo repository (async PyMongo, date codec, upgrade-on-read), `ResumeService` (id / external id / keyset paging with opaque cursors), routes `GET /resumes`, `/resumes/{id}`, `/resumes/by-external-id/{id}`, `/health/ready`. Central caps in `app/core/limits.py`.
- 2026-12-18: Indexes defined once in `app/repositories/indexes.py`, created at startup (the app still starts if Atlas is down, and ready reports 502).
- 2026-12-18: The integration index test caught a real COLLSCAN: a partial unique index on `external_id` is not used by plain equality. The query now carries `$type: "string"`. Query builders are shared by the repository and the index tests.
- 2026-12-18: Synthetic resume generator, seed/create-indexes scripts with a cloud guard, index benchmark (11k resumes: indexed 0.9–3 ms vs full scan 25–60 ms; keyset deep page 21 keys vs skip() 10,021). Results in `docs/indexing.md`.
- 2026-12-18: Gate now includes integration tests (local Atlas in CI too) and type-checks `scripts/` (which caught a wrong return type). 98 tests, 100% coverage, gate PASS. Docker smoke with no DB: health 200, ready 502.

## Phase 4: Ingest + richer resume sections (`feature/4-ingest`)

- 2026-12-19: Phase 3 approved. PR #3 merged into `mock`. Branched `feature/4-ingest`. First commit: architecture doc, diagram and README updated for resume sections, match %, highlights, similar resumes and the JD-matching bonus.
- 2026-12-19: Resume `schema_version` 2 (contact, certifications, projects, languages, raw sections, file) with a v1→v2 upgrade on read. Embeddings stored but never read back.
- 2026-12-19: Interfaces + adapters for file store (local / R2), extractor (rules / Groq), embedder (hash / fastembed), chosen in one factory. Config validates that each chosen provider is fully configured and that staging/production have an API key.
- 2026-12-19: Upload routes, `ingest_jobs` queue in Mongo with atomic claiming and lock expiry, in-process worker with retry/fail rules, PDF download route, API-key guard on writes. Decision 004.
- 2026-12-19: Contact details are found by regex and redacted before the extractor; a test checks they never reach the extractor or the logs. Duplicate external ids now surface as `ConflictError` from the repository.
- 2026-12-19: The ingest-job integration test caught that `create` returned microsecond timestamps while Mongo stores milliseconds; `now` is truncated in the repository.
- 2026-12-19: Gate PASS: 198 tests, 99.5% coverage, incl. end-to-end upload → worker → resume against local Atlas and explain checks on the claim and dedupe queries.
- 2026-12-19: Groq connected locally (key only in `.env`). `llama-3.1-8b-instant` was retired, so the default is now `openai/gpt-oss-20b`. LLM skill aliases are normalised and years are computed from job dates. Tests are pinned to the offline providers.
- 2026-12-19: Task-giver answers: recruiters search; ids are unique; show a snippet or the full resume; resumes are a preloaded set loaded by a script. Added `scripts/load_resumes.py` (folder of PDFs, id = file name, safe to rerun, summary of done/failed). Live run with Groq: 5 synthetic PDFs in 9 s (~1.8 s each). Gate PASS, 207 tests.

## Phase 5: Knowledge base (`feature/5-knowledge-base`)

- 2026-12-19: Phase 4 approved. PR #4 merged into `mock`. Branched `feature/5-knowledge-base`. Starting with the KB checkpoint questions before any code.
- 2026-12-19: KB checkpoint answered: O*NET + best extras, tech now but domain-agnostic, parent matches rank lower, auto-accept LLM proposals at >= 0.85. Recorded in decision 005.
- 2026-12-19: Built the KB: curated core (`app/kb/tech_core.toml`) + O*NET 31.1 importer, precomputed ancestors, tagging at ingest (skills, ancestors, categories, certifications), unknown-term counts, LLM proposer, review endpoints, synonyms, targeted re-tag. The merge rule had to keep kinds apart (a cycle) and ignore O*NET parents for curated skills (AWS under "database").
- 2026-12-19: Live check on local Atlas: real O*NET import = 8,920 skills, 10 conflicts, ~4.6 s incl. re-tag of 2,000 resumes. 5 PDFs via Groq: certifications wrongly tagged a category ("Data Engineer" -> data), fixed to skills only; Groq shortened names, prompt now keeps them as written. `propose_kb` auto-accepted databricks, next.js and helm (0.9-0.95) and re-tagged their resumes.

## Phase 6: Keyword search + filters (`feature/6-keyword-search`)

- 2026-12-19: Phase 5 approved. PR #5 merged into `mock`. Branched `feature/6-keyword-search`.
- 2026-12-19: Found that the "local Atlas" on 27017 was a plain MongoDB Windows service (no Atlas Search). Atlas Local now runs on 27018 (`MONGO_PORT`); CI already used Atlas Local.
- 2026-12-19: Built keyword search: `POST /search/keyword`, KB-aware query reading, Atlas Search compound (filters + ranking with KB synonyms, fuzzy, skill boosts), facets, highlights, match %, `searchAfter` paging. Decision 006.
- 2026-12-19: Probing real Atlas Search caught three problems. Synonyms turned multi-word queries into phrases (fixed with `matchCriteria: any`). Text scores outranked skill coverage (boosts resized). `$searchMeta` counts stop at 1,000 by default.
- 2026-12-19: Search benchmark at 11k: highlighting 16 fields doubled latency; now only section text is highlighted. Whole keyword search p95 is 40-93 ms (target 150).
- 2026-12-19: Review feedback. Deleted the old `job_portal_mongo-data` volume after checking a copy: it held only Mongo system databases (logs), no app data. Compose Atlas Local runs on 27018.
- 2026-12-19: Match % is now ATS-style (skills 40, title 20, experience 20, keywords 10, certifications 5, requirements 5). A skill counts only with evidence in jobs, experience or projects. Filter-only browsing is ranked by fit and scored. Existing data needs `import_kb --retag` for evidence.
- 2026-12-19: Relevance results are now ordered by match % (the best 60 are scored and sorted per page), so a lower % never sits above a higher one. A 100-row window broke the 150 ms target; 60 keeps p95 at ~133 ms.
- 2026-12-19: Replaced the scored window with an engine-computed match %: each part is constant-score clauses, so Atlas ranks by the % itself on every page; added `min_match`. Compared against scoring 60/300/500 in Python (docs/indexing.md): exact order at p95 ~120 ms vs 200-300 ms. Title fit now uses titles stored by recency (needs `import_kb --retag`).

## Phase 7: NLP search (`feature/7-nlp-search`)

- 2026-12-19: Phase 6 approved. PR #6 merged into `mock`. Branched `feature/7-nlp-search`. Starting with the NLP checkpoint questions.
- 2026-12-20: NLP checkpoint answered: phrases → filters (numbers/places/certs filter, words like "senior" only score), seniority bands (junior 0-2, mid 2-5, senior 5+, lead 8+), bge-small embeddings, semantic = 15 of the match %, similar resumes by skills + experience (5 shown), relevance labels auto-generated with a user spot check.
- 2026-12-20: Atlas Local 8.0 can't nest a vector operator in `compound`, and `$scoreFusion` needs 8.2. Chose an exact `$vectorSearch` pool (500 closest) whose closeness levels become constant-score `in _id` clauses in the same `$search`, so order is still match % order. Measured re-ranking in Python instead: windows of 135-5,519 resumes per page.
- 2026-12-20: Embedder gained `embed_query` (BGE instruction, LRU of 1,024) and `name`; each vector stores `embedded_with`. `scripts.embed_resumes` backfills stale vectors (11k with bge-small in ~13 min, 4 batches at once). Vector index `resume_vector` added (exact search: 28-45 ms at 11k).
- 2026-12-20: Calibrated meaning on 11k bge-small vectors: query vs resume 0.60 (nothing) to 0.85 (full), resume vs resume 0.75 to 0.95.
- 2026-12-20: Phrase reading (`query_phrases.py`): years, places (checked against real locations), certificates (via the KB), seniority bands. `POST /search/nlp` and `POST /resumes/{id}/similar`. Fixed: phrases read as filters weren't reaching the search plan at first (caught on real data).
- 2026-12-20: Relevance eval: 30 generated queries, mean precision@10 0.88 with bge-small (target 0.8). Weak spots are role-named categories ("devops engineer in denver"); a 30/30 skills/title split measured 0.93, left for the user to decide. NLP p95 161-202 ms, similar 170 ms. Gate: PASS.
- 2026-12-20: Meaning reads the work: the embedded text is headline, summary, experience bullets, projects and certificates (the skills list is dropped). Vectors are tagged `model#text-v2`, so the backfill redoes v1 vectors. Weights stay skills 40 / title 20 (user).

## Phase 8: Scale + quality (`feature/8-benchmarks`)
- 2026-12-20: Phase 7 merged into mock (PR #7). Branch `feature/8-benchmarks` created from mock.
- 2026-12-20: `scripts.benchmark` (p50/p95 per search type, through the API, 150 new queries each) and `scripts.tune_pool`; results go to `docs/eval/results.json`, which two new gate checks read (latency caps, precision@10 >= 0.8, measured on >= 10k resumes).
- 2026-12-20: First fair run missed keyword (p95 279 ms) and NLP (620 ms). Fixes: embedding model on 4 threads (query 64 -> 15 ms; all cores slowed the database too), facet counts without match-% clauses when filtered (half the time, same counts on 60 plans), meaning pool 500 -> 300 (precision flat 100-750; Atlas allows 1,024 clauses per query, so ~900+ fails), model loaded at startup.
- 2026-12-20: Result on 11k: p95 ID 15 ms, keyword 126 ms, NLP (new query) 272 ms, similar 155 ms; precision@10 0.867. Report: docs/report.md, decision 008.

## Phase 9: Recruiter UI (`feature/9-ui`)
- 2026-12-20: Phase 8 merged into mock (locally; GitHub CLI credentials had expired). Branch `feature/9-ui` created from mock.
- 2026-12-20: UI checkpoint answered: React + Vite; Search and Resume view pages; results list + preview pane; blue, professional look. JD matching moves to Phase 10 with its endpoint (option B).
- 2026-12-20: `web/` built: search (natural language / keywords / resume ID, filter pills from facets, match % and missing terms, load more) beside a resume preview; full profile at `/resumes/<id>` with match breakdown and 5 similar candidates. Search state lives in the URL.
- 2026-12-20: The API serves the built UI (`app/api/web_router.py`, `WEB_DIR`); the Dockerfile builds it in a Node stage; CI checks the image serves both. Gate gained "web UI (tsc + vitest)": 16 tests, 100% lines. Checked by hand on the 11k set (933 results for "senior python engineer in Austin, 5+ years"). Decision 009.
- 2026-12-20: User's review: start on a list of people, side panel on click, show the actual resume with a download at the bottom, clickable GitHub links, no filler words under "Missing", specific resumes with prominent projects, experience, certifications and summary. Chose richer synthetic data with PDFs, a people list with a side panel, and real terms only under "Missing".
- 2026-12-20: Generator rewritten around 12 career tracks with typed skill slots (a bullet asks for a language, a database, ...), so sentences stay true; every resume gets a PDF (fpdf2). `Job.bullets` added (additive), `?inline=true` on the file route, and the filler-word list grew (with typo catching). The 11k eval set was rebuilt with PDFs and re-embedded.
- 2026-12-20: Found on the new data: "data scientist" returned only data engineers (the word "data" was read as the data category, worth 40 of the 100 points). A category naming the role ("data scientist", "security engineer") is now judged against job titles instead. Three role-only queries added to the relevance eval.
- 2026-12-20: Re-measured on the rebuilt 11k: precision@10 1.00 (33 queries; the synthetic set is now too easy to separate good from great), p95 ID 13 ms, keyword 145, NLP 287, similar 184 (all under the caps). Embedding the longer resumes took ~60 min (was ~13).

## Phase 10: Job description matching (`feature/10-jd-matching`)
- 2026-12-20: Phase 9 merged into mock (locally). Branch `feature/10-jd-matching` created from mock.
- 2026-12-20: Checkpoint answered: rules + KB with the LLM when set; requirements as editable chips; nice-to-haves count less and are never missing; one shortlist per job, with notes.
- 2026-12-20: Match % gained a `preferred` part (weight 10). `/jobs` routes: read a description (Groq first, rules as fallback), match, save jobs, shortlist with notes (an array in the job, capped at 200 and added atomically). Jobs page in the UI: paste, edit chips, ranked list with the same side panel, shortlist tab. Decision 010.
- 2026-12-20: Tried on the 11k set: a "Senior Data Engineer, Austin, 5+ years" description was read correctly by the LLM, and the top 5 were all senior data engineers in Austin. 1,618 candidates matched.
- 2026-12-20: Job matching added to `scripts.benchmark` (cap 400 ms p95). Not recorded: the laptop was on battery, and back-to-back runs of unchanged code varied 2x (keyword p95 153–296 ms; the Phase 9 code measured in the same conditions was just as slow). The last fair measurement stays in `docs/eval/results.json` until a re-run on mains power.

## UI polish after the public demo (`feature/11-ui-polish`)

- 2026-12-20: One search box: a resume ID opens that resume (falls back to search when no resume has it), anything else runs plain-language search. The mode picker is gone.
- 2026-12-20: Filters are checklists with counts (tick several); filters with no values are hidden; ticked ones show as chips below instead of being added beside the bar.
- 2026-12-20: The side panel shows a loading card until the picked resume arrives (it showed blank or the previous person); the PDF tab has an "open in a new tab" button (phones can't show PDFs inline).
- 2026-12-20: Phone layout (≤860 px: full-screen preview; ≤640 px: stacked header, larger touch targets). Shortlist rows get their card padding back.
- 2026-12-20: Request words ("give", "show", "list", …) and common English function words are stopwords, so "give me python developers" no longer lists "give" as missing. Typo-catching uses only the conversational words, so "profiler" or "providers" stay real terms.
- 2026-12-20: Type-ahead suggestions: `GET /api/v1/search/suggest` completes the last words typed from the commonest 1,000 skills, current titles and locations (one facet query, cached 10 min). README and architecture docs now describe the Render + Atlas + Groq stack (no Cloudflare).
- 2026-12-20: Back to the three search types beside the box (natural language, keywords, resume ID), at the user's request; suggestions stay, and are off in Resume ID mode.
- 2026-12-20: Match %: the title is a bonus, not a gate. Weights title 20 -> 10, keywords 10 -> 20; a searched word counts fully in experience or projects, half when only listed elsewhere, and earns half its title credit from the work. A "monolith" search now scores someone who built one but never held it in a title 83% (was 33%).
- 2026-12-20: Local Mongo gets a fixed hostname (mongo). Atlas Local names its replica set after the hostname and stores it in the volume, so a recreated container with a new id shut itself down after a minute. Search indexes still live in the container and need scripts.create_indexes (~30 s) after a recreate.
- 2026-12-20: Keyword search reads a place anywhere in the query ("python austin tx") as the location filter; before, locations weren't searched text, so it found only people mentioning the city. Name parts like "new" or "co" only count with a neighbour. On 11k: "austin, tx" -> 1,618, all in Austin. Decision 006 addendum.
- 2026-12-20: Results come in numbered pages (Previous, page numbers, Next, "Page 3 of 81") instead of "Show more", on search and job matches. The API pages by cursor, so the numbers reach the pages seen plus the next; pages seen are kept, so going back costs no request.
- 2026-12-20: Keyword results hide the match % (badge, breakdown, Minimum match) unless a skill was searched: for a company, word or place every result holds it, so it read 100% for nearly everyone (the user's choice). NLP and job matching keep it.
- 2026-12-21: Fix: page 2 crashed in Chrome. The scroll-to-top effect returned scrollIntoView's result, which newer browsers make a promise, and React called it as the cleanup. Test now fakes that.
