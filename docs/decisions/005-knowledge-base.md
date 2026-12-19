# 005: Knowledge base (skills, aliases, parents)

**Status:** accepted (2026-12-19)

## What it is for
It lets a search for "cloud" find a resume that only says "AWS", and lets "k8s", "Kubernetes" and
"CKA certified" all count as the same skill. Every skill has one id, a name, aliases, parents and
precomputed ancestors. Resumes store canonical ids, not the raw words.

## Checkpoint answers (user, 2026-12-19)
- **Sources:** O\*NET Technology Skills, plus whatever else is best. It must also work for non-tech
  domains later, but it covers tech only for now.
- **Parent matches:** they match, but rank lower than direct matches.
- **LLM proposals:** auto-accept at confidence ≥ 0.85, otherwise send for review.

## Choices
| Choice | Picked | Over | Why / trade-off |
|---|---|---|---|
| Sources | **Curated core** (`app/kb/tech_core.toml`: 19 recruiter categories, ~90 skills with aliases) **+ O\*NET 31.1** (8.7k tools, 134 categories) | ESCO, Stack Overflow tags, Lightcast, Wikidata | O\*NET is free (CC BY 4.0) and broad, but its categories are not what recruiters search for ("Object or component oriented development software"), so a small curated core maps them onto searchable ones ("programming"). SO tag synonyms are CC BY-SA, which would oblige us to share the KB alike, so they were skipped. ESCO can be added later for non-tech domains |
| Domain | A `domain` field on every skill (`"tech"` now) | Tech-only schema | The user wants other fields later. A new domain is just a new core file |
| Merge rule | Entries with a shared term merge. **The curated core is added first and wins.** Only like kinds merge (a skill never swallows a category); a clash is logged as a conflict | Name-only match | The real import gave 10 conflicts, all reviewed as correct to keep apart. Merging across kinds once created a parent cycle |
| Parents of curated skills | Curated parents only; O\*NET parents are ignored for them | Union of both | O\*NET files AWS under "database", which would surface AWS-only resumes for a database search |
| Hierarchy | **Precomputed `ancestors`** (nearest first, cycles rejected at build) stored on skills and resumes | `$graphLookup` at query time | Searches are a plain indexed match. Cost: a parent change needs a re-tag (`--retag`, targeted after an accept) |
| Resume fields | `skills` (direct) · `skill_ancestors` (inherited) · `skill_categories` · `unmapped_skills` · `certifications[].skills` | One merged list | Separate fields let Phase 6 rank direct matches above parent matches, as agreed |
| Certifications | Matched on n-grams, **skills only** (never categories) | Every term | "AWS Certified Data Engineer" → `aws`, not the `data` category |
| Unknown terms | Counted in `kb_candidates` (≤ 64 chars, ≤ 5 words) | Dropped / auto-added | Nothing is lost, and the most common unknowns go to the LLM first |
| Growing | `scripts/propose_kb.py`: terms seen ≥ 2 times, batches of 20 to Groq. ≥ 0.85 auto-accepted (`source: auto`), lower kept `pending` for `POST /kb/candidates/{term}/accept` or `/reject` | Always review | The user's choice. Proposals can only use parents that already exist, so the LLM cannot invent categories |
| Removal | **Deprecate, never delete** (`deprecated`, `replaced_by`). Deprecated skills hold no terms | Delete | Old resume tags keep resolving; a backward-compat rule |
| Uniqueness | Unique partial multikey index on `terms` | App-side checks | Two skills can never claim the same word, even with concurrent accepts |
| Search synonyms | Written to `kb_synonyms` (Atlas Search "equivalent" mappings) on every import and accept | Hand-kept list | Used by keyword search in Phase 6 |

## Live check
- The real O\*NET import gives 8,920 skills and 10 conflicts. Writing them to local Atlas took ~4.6 s, including a re-tag of 2,000 resumes.
- Loading 5 PDFs with Groq left `databricks`, `next.js` and `helm` unknown, each seen twice.
- `propose_kb` accepted all three in one call:
  - helm → kubernetes → devops/cloud, confidence 0.9.
  - Every affected resume was re-tagged.

## Attribution
This product includes information from the O\*NET 31.1 Database by the U.S. Department of Labor,
Employment and Training Administration (USDOL/ETA), used under the CC BY 4.0 licence. USDOL/ETA has
not approved, endorsed or tested these modifications.
