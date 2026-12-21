# 010: Job description matching and shortlists

**Status:** accepted (2026-12-20)

At the Phase 10 checkpoint the user chose:
- **Reading a description:** rules plus the knowledge base, with the LLM when one is configured.
- **Review step:** the extracted requirements shown as editable chips.
- **Nice-to-haves:** count less and are never shown as missing.
- **Shortlists:** one per saved job, with a note on each person.

| Decision | Chosen | Alternatives | Why / trade-off |
|---|---|---|---|
| Reading a description | `POST /jobs/read`. The Groq LLM (`app/adapters/groq_jd_reader.py`) reads it when `EXTRACTOR=groq`. On any failure, or offline, the rules read it (`app/services/jd_reader.py`): a "Title:" line or the first short line; lines under a "Nice to have / Preferred / Bonus" heading, or saying "a plus", are nice-to-haves; skills are the KB skills named (categories left out); years come from "5+ years" or the title's seniority; places from "based in / located in / Location:" when some resume has that place; certifications from "X certified" | LLM only; rules only | Matching works offline and when the free quota runs out. Either way, skills end up as KB ids, so chips, scoring and search use the same ids. `read_by` says who read it |
| Review | The requirements come back as editable chips (required, nice to have, locations, certifications) plus title and years. Every edit re-ranks | Use the reading as is | A reading is a guess. The recruiter fixes it in seconds and sees the ranking change |
| Scoring | The search's match-% clauses (`match_score.py`) with one new part, `preferred` (weight 10, a quarter of skills' 40). Nice-to-haves are judged like skills (used at work, related, certified, mentioned) but never listed as missing. Years only score, as a band like "senior", so a 4-year person for a 5+ job ranks a little lower and is not hidden. Places and certifications filter. The title is judged against job titles; a role word ("data" in "data engineer") counts as a title category, as in search | A separate scorer for jobs | One scorer means relevance order equals match % order, and the breakdown explains every result the same way. The weight is a guess, easy to change |
| Storage | `job_postings` collection; the shortlist is an array inside the job, capped at 200 (`MAX_SHORTLIST`) | A shortlist collection | It is read and changed with its job and stays small. Adding is one atomic update that checks "not listed yet" and "room left", so two recruiters can't break the cap. Name and headline are copied in when someone is added, so the list needs one read (a later name change isn't reflected) |
| Naming | "Jobs" in URLs and the UI, "posting" in code | "Job" everywhere | "Job" already means an upload job (`/ingest/jobs`, `IngestJob`) |
| Saving | A new job is saved on the first shortlist add; after that every edit saves (`PATCH /jobs/{id}`) | A "Save" button | Nothing to forget. Reading and ranking alone save nothing |
| Write access | `/jobs` writes need no API key | The shared `X-API-Key` like ingest and the KB | The browser UI can't keep a shared secret. A job holds only what recruiters typed and changes no resume. **Limit:** anyone who can reach the app can edit jobs and shortlists, so in production either put the app behind access control or add accounts (a later phase) |
| Latency | Job matching joins the benchmark (`job`: 150 generated requirement sets from the synthetic career tracks, each with 4–6 required skills, 0–3 nice-to-haves, often years, sometimes a place). The gate's p95 cap is 400 ms | Search's 300 ms cap | A description asks much more than a query, and it runs once per edit, not once per keystroke. **Not measured yet:** on 2026-12-20 the laptop was on battery, and the same Phase 9 code ran 25–85% slower than its recorded run. Over four runs job matching had a p95 of 217–605 ms (median 143–387). The recorded results stay at the last fair run until a re-measure on mains power |
