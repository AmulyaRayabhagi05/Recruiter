# 001: MongoDB Atlas for data, keyword search and vector search

**Status:** accepted (2026-12-18)

## Decision
One MongoDB Atlas cluster holds resumes, the skills knowledge base, the jobs queue, and serves
keyword search (Atlas Search, Lucene BM25) and semantic search (Atlas Vector Search, HNSW).
Local and integration testing use the `mongodb/mongodb-atlas-local` image, which has both.

## Why
- Resumes are nested documents (jobs, education, skills), which fit the document model with no joins.
- Atlas Search has native **synonym collections**, so the knowledge base (AWS ↔ Amazon Web Services) feeds
  keyword search directly. Fuzzy matching and facets come built in.
- `$vectorSearch` supports **pre-filters**, so filters don't cost recall.
- The free M0 tier includes both search types. That means one system and $0.

## Trade-offs accepted
- Search indexes are eventually consistent (about 1 s after a write). That's fine for resume search.
- Atlas-specific search features mean lock-in. A move would mean rewriting `app/repositories/` only.
- The hierarchy (AWS → Cloud → Infrastructure) is precomputed onto each resume instead of walked at query
  time. The cost: hierarchy edits trigger a background re-tag.
- M0 limits: 512 MB storage and a small number of search indexes. So: one search index and one vector
  index, and PDFs live in R2.

## Rejected
Postgres + pgvector. It's equally fast for vectors and better for relational data, but synonyms, fuzzy
matching and facets would have to be hand-built. It wins only if the app becomes relational-heavy.
