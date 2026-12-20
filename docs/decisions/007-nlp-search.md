# 007: NLP search and similar resumes (phrases, meaning, vector search)

**Status:** accepted (2026-12-20)

## Request and result
- `POST /api/v1/search/nlp` takes the same body as keyword search and returns the same page.
- `understood` also says what was read from the query: years, places, certificates,
  seniority, and whether meaning was scored.
- `POST /api/v1/resumes/{id}/similar` returns resumes like that one, 5 by default, with
  optional `filters`, `limit`, `cursor` and `min_match`. The resume itself is never listed.
- Every result has a **match %**. NLP and similar results add a `meaning` part.

## The user's checkpoint answers (2026-12-20)
| Question | Answer |
|---|---|
| What "intent" covers | Phrases become filters, as well as KB synonyms and categories |
| Strictness | Numbers, places and certificates **filter**. Fuzzy words ("senior") only **score** and never hide anyone |
| Seniority | junior/entry 0–2 years, mid 2–5, senior 5+, lead/staff/principal 8+, plus the word in job titles |
| Embedding model | bge-small (384 numbers, in the container) |
| Meaning's weight | 15 of the 100 points. The ATS parts share the other 85 |
| Similar by | Skills used at work and experience (years, current title), plus meaning. Show 5 |
| Quality labels | Generated from the synthetic data's true profiles, then spot-checked by the user |

## Choices
| Choice | Picked | Over | Why / trade-off |
|---|---|---|---|
| Reading phrases | Regular expressions over the normalised query (`app/services/query_phrases.py`) | An LLM in the search path | Microseconds instead of 0.4–2 s, and the user ruled an LLM out. Trade-off: only the phrasings written down are understood ("5+ years", "3-5 years", "at least 4 years", "under 2 years", "in X", "near X", "X certified", "certified in X") |
| Places | "in X" is a place only if some resume's location contains X. One query checks all candidates (power-of-two scores, the top bit names the best). The filter is a phrase on `location` | Every word after "in" | "kubernetes in fintech" must not become a location filter that finds nobody. The keyword `locations` filter stays exact |
| Certificates | "AWS certified" is a filter on the KB skill the certificate proves. The subject word stays in the query, so using AWS at work still scores | Matching the certificate name | Names vary ("AWS Certified Solutions Architect – Associate"), and the KB already maps certificates to skills. An unknown subject ("CISSP certified") stays a plain word |
| Meaning in the % | One exact vector search returns the 300 resumes closest to the query (500 until Phase 8's tuning). Their closeness (0–1, in 1/15 steps) becomes constant-score `in _id` clauses inside the same Atlas `$search`, so the engine still adds up the whole %, and order is % order on every page | (a) a vector operator inside `compound`; (b) re-ranking a window in Python; (c) `$rankFusion` / `$scoreFusion` | (a) Atlas Local 8.0 refuses: "vectorSearch is not allowed to be nested". (b) is exact only inside the window, and the window was 135–835 resumes for typical queries and 5,519 for "engineer". (c) needs MongoDB 8.1/8.2 and gives a fused rank, not our %. Trade-off: resumes outside the 300 closest earn no meaning points, and each pooled resume is a clause in a query Atlas caps at 1,024 clauses |
| Closeness scale | Cosine mapped linearly: query vs resume from 0.60 (nothing) to 0.85 (full); resume vs resume from 0.75 to 0.95. When the pool is full, its last cosine becomes the floor | Raw cosine | Measured on the 11k eval resumes: unrelated resumes sit at 0.56–0.65 and good ones at 0.75–0.87. Raw cosine would give everyone about 9 of the 15 points. The pool-edge floor avoids a jump at the pool's edge |
| Vector search | `exact: true`, with the plan's id and years filters (`resume_vector` index) | Approximate HNSW (`numCandidates`) | 28–45 ms at 11k with true nearest neighbours, and the same answer on every page. Approximate search had recall 1.0 at 2× candidates but wasn't faster at this size. Switch past ~100k resumes |
| Query vector | The query minus the phrases read as filters, with the BGE instruction ("Represent this sentence for searching relevant passages: "). Recent query vectors are kept in an in-process LRU of 1,024 | Embedding the raw query, or Redis | Filters already handle "in Austin, 5+ years", so meaning stays on the role and skills. Paging repeats the query, and one embedding costs ~50 ms of CPU |
| Seniority | A years band scores the experience part. The word is judged against job titles only, not as a keyword. A years filter, when given, wins | Filtering by the band | The user's rule: fuzzy words never hide anyone |
| Similar resumes | Up to 15 of its used skills, its current title's words, years ±2 (scored), and meaning from its stored vector. No counts or facets. Location, school and the person are ignored | Vector only | The user chose skills and experience first. The tags already exist, so this is the same engine query |
| What is embedded | Headline, summary, then the **work**: the experience section text (bullets, titles, companies) and projects, then certificate names; at most 2,000 characters (bge-small's 512 tokens). The skills list is left out. Without section text, "title at company" for each job stands in | Embedding the skills list too (v1) | The user's rule: what someone did decides fit, so a skill that is only listed earns nothing in meaning either, the same as in the ATS parts. Skills (40) still outweigh title (20); the user kept those weights |
| Vector bookkeeping | Each vector stores `embedded_with`: the model's name plus the text recipe (`BAAI/bge-small-en-v1.5#text-v2`). `python -m scripts.embed_resumes` re-embeds any resume whose vector is missing or made by another model or recipe, four batches at once | Re-embedding everything | Vectors from two models (or two recipes) can't be compared. The backfill can stop and restart. Measured at about 14 resumes/s with bge-small on this machine, so 11k takes ~13 min |

## Limits
- `SEMANTIC_POOL` = 300: the resumes that can earn meaning points (tuned in Phase 8: precision@10 was flat from 100 to 750, see `docs/report.md`).
- `MAX_SIMILAR_SKILLS` = 15.
- `DEFAULT_SIMILAR` = 5.
- `QUERY_VECTOR_CACHE` = 1,024.
- `MAX_PLACE_WORDS` = 3.

All are in `app/core/limits.py`.

## Quality and speed (2026-12-20)
- **Relevance.** Mean precision@10 over 30 generated queries is **0.88** ([docs/relevance.md](../relevance.md)).
  - The weak queries name a category that is also the role: "devops engineer in denver", "lead backend engineer", "junior frontend developer".
  - In those, the 40-point skills part outweighs the 20-point title part.
  - A 30/30 split measured 0.93. The user kept 40/20 (skills outweigh title), and had meaning read the work instead.
  - Phase 8 numbers (0.867, latency after tuning) are in [docs/report.md](../report.md) and [decision 008](008-scale-and-quality.md).
- **Latency, p95 on 11k resumes:**
  - NLP search: 161–202 ms. A query's first embedding adds ~50 ms.
  - Similar resumes: 170 ms.
  - Details in [docs/indexing.md](../indexing.md).
