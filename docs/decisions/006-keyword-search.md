# 006: Keyword search (Atlas Search, filters, facets, highlights, match %)

**Status:** accepted (2026-12-19)

## Request and result
`POST /api/v1/search/keyword`. The JSON body holds:
- `q`
- `filters`
- `sort`
- `limit`
- `cursor`

Each result is a card:
- Name, headline, location, years and skills.
- A **match %**, with the matched and missing terms.
- Up to 3 **highlights**, each saying which section matched and which words.

The full resume is one call away (`GET /resumes/{id}`), and contact details are never part of a result. The first page also carries the total and facet counts.

## Choices
| Choice | Picked | Over | Why / trade-off |
|---|---|---|---|
| Engine | **Atlas Search**: one index, `resume_search` | `$text` index, regex | Ranks results (BM25), handles synonyms, typos, highlights and facets, and filters inside the same index. The no-index alternative, a regex scan, is in `docs/indexing.md`. It is Atlas-only, so locally we run Atlas Local in Docker |
| Mapping | `dynamic: false`, with every field listed in `app/repositories/indexes.py` | Dynamic | Contact details and the embedding never enter the index, and the index stays small (M0 has storage and index limits) |
| Exact match | `token` fields with a lowercase normalizer (company, title, location, language, certification name) | A keyword analyzer | One field serves both `in`/`equals` filters and facet counts. Facet values come back lower-cased |
| Query reading | The KB finds known skills in `q` (longest phrase first): "aws k8s fintech" gives the skills `aws` and `kubernetes` plus the word "fintech". A short stopword list ("and", "with", "years" …) is dropped | Plain text only | Lets a query rank on skills, and the response shows how the query was understood (`understood`) |
| Skill evidence | At tagging, a skill counts as **used** only if it appears in a job title, the experience or projects text, or a project's skill list. The resume stores `evidenced_skills`, `evidenced_ancestors` and `category_strength` (how many used skills fall in each category) | Trusting the skills list | This is how an ATS and a recruiter read a resume: a skill in the skills list alone proves little. The user chose this rule. Trade-off: existing resumes need `python -m scripts.import_kb --retag` to get evidence |
| Ranking | `compound`. `filter` clauses narrow, including "matches the query" (its words with KB synonyms or one typo, or a skill it names). `should` clauses are the **match % itself**: every way to meet each asked item is a clause with a constant score of its points. Ways that are worse exclude the better ones (`mustNot`), so each item scores once. Atlas adds them up, so its score is the %, and relevance order is % order on every page | BM25 text ranking with skill boosts, then re-scoring a window in Python | Exact order and a free minimum-% cutoff at ~+40 ms p95. A Python window was exact only inside it and missed most of the true top 60 for multi-word queries; scoring 300+ cost 200–300 ms ([measurements](../indexing.md)). Trade-off: ties (same %) keep the engine's stable order, not text relevance |
| Synonyms | Atlas synonym mapping `kb` on the `kb_synonyms` collection, rewritten by every KB import or accept. `matchCriteria: "any"` | Expanding the query ourselves | Atlas applies them at query time, and a KB change needs no re-index. Without `matchCriteria: "any"`, a multi-word query with synonyms was treated as a phrase and found nothing |
| Required skills | Met if the skill is stated, implied through the KB, certified, or present as an unmapped term | Stated only | "Must have cloud" includes an AWS-only resume, and a skill the KB doesn't know yet is still searchable |
| Facets | `$searchMeta` with the same compound, run alongside the search, first page only | Facets on every page | Counts don't change while paging, and each count costs a second query |
| Paging | `searchAfter` tokens (opaque cursor). A forged token gives 422 | skip/offset | Same reason as for keyset paging on lists: page N costs the same as page 1 |
| Sort | `relevance` (or newest first when there is nothing to rank by), `newest`, `experience` | — | — |
| Match % | **ATS-style parts**, each 0–100, weighted and re-weighted over only what was asked: skills **40**, title **20**, experience **20**, keywords **10**, certifications **5**, other requirements (company, location, language) **5**. A skill earns 1.0 when used at work, 0.75 when implied by a used skill, 0.5 when only certified or only in the text, **0** when only listed. A category earns min(1, used skills in it / 3). **Title:** each asked title word, exact title or category counts 1.0 if the current job title meets it, 0.7 the job before, 0.5 older. Experience, certifications and requirements are filters, so every result meets them. One definition (`score_clauses`) feeds both the engine and the explanation (`explain`): the page's text clauses are answered by one small query (power-of-two scores tell which held), the rest from the result's fields. A gap between the two is logged as `search.score_drift` | The raw engine score; plain coverage | A BM25 score means nothing to a recruiter, and plain coverage rewarded keyword-stuffed skills lists. The same scorer will score pasted job descriptions in Phase 10. Title levels are stored at tagging (`titles`), so existing data needs `import_kb --retag` |
| Result order and minimum | Relevance results come highest match % first. `min_match` (1–100) returns only results at or above it, and paging ends at the first one below. It needs relevance sort and something to score, or the request gets a 422. Newest and experience sorts keep their own order | Sorting a scored window | See Ranking |
| Index lifecycle | Created at startup and by `scripts.create_indexes`. Updated only when our definition is no longer contained in the one Atlas stores (Atlas echoes it back with defaults added). Plain MongoDB without Atlas Search: a logged warning, and search answers 502 | Recreate every start | No rebuild on every deploy. Trade-off: a field removed from the definition isn't noticed, so drop the index by hand |

## Limits
`app/core/limits.py`:
- Query: up to 200 characters.
- Filters: up to 20 values each, 100 characters per value.
- Years: 0–60.
- Page size: ≤ 100.
- Cursor: ≤ 500 characters.
- Highlights: 3 per result.
- Facets: 20 buckets each.
- Text clauses answered per page: 24 per query (32-bit score), more in extra queries.

## Addendum (2026-12-20): places in a keyword search
A resume's location is a filter field, not searched text, so "austin, tx" as keywords found
only the few people who mention the city in their write-up. Keyword search now reads a place
from its leftover words (not known skills), with no "in" needed: the longest run of up to 3
words that some resume's location contains becomes the location filter, as NLP search does
after "in". Name parts that are ordinary words alone ("new", "co", "san") only count with a
neighbour, so "new grad" stays words. Cost: one small extra search query when words remain.
