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
| Ranking | `compound`. `filter` clauses narrow the results without scoring. `should` clauses rank: text with **KB synonyms** + fuzzy text (one edit, ×0.5) + each known skill as stated **×10**, certified ×7, implied ×4 | One text query | Implied matches still count but rank lower (the Phase 5 decision). Boosts are sized above text scores (~2–5 per clause), so having more of the asked-for skills beats repeating words |
| Synonyms | Atlas synonym mapping `kb` on the `kb_synonyms` collection, rewritten by every KB import or accept. `matchCriteria: "any"` | Expanding the query ourselves | Atlas applies them at query time, and a KB change needs no re-index. Without `matchCriteria: "any"`, a multi-word query with synonyms was treated as a phrase and found nothing |
| Required skills | Met if the skill is stated, implied through the KB, certified, or present as an unmapped term | Stated only | "Must have cloud" includes an AWS-only resume, and a skill the KB doesn't know yet is still searchable |
| Facets | `$searchMeta` with the same compound, run alongside the search, first page only | Facets on every page | Counts don't change while paging, and each count costs a second query |
| Paging | `searchAfter` tokens (opaque cursor). A forged token gives 422 | skip/offset | Same reason as for keyset paging on lists: page N costs the same as page 1 |
| Sort | `relevance` (or newest first when there is nothing to rank by), `newest`, `experience` | — | — |
| Match % | Coverage of the asked-for terms. Query skills, query words and required skills each count: stated or certified **1.0**, implied **0.75**, words only **0.5** (typos within one edit count) | The raw engine score | A BM25 score means nothing to a recruiter. The breakdown (matched, missing) explains the number. **Provisional:** the Phase 7 checkpoint sets the weights and adds semantic similarity. Browsing with filters only returns `match: null` |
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
