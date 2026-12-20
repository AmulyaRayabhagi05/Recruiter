# 008: Scale and quality (measuring, tuning, and the gate's search targets)

**Status:** accepted (2026-12-20)

Phase 8 measured every search type on 11,000 resumes and tuned it to the plan's targets.
The numbers, before and after, are in [docs/report.md](../report.md).

| Decision | Chosen | Alternatives | Why / trade-off |
|---|---|---|---|
| How the gate checks speed and relevance | `scripts.benchmark` and `scripts.relevance_eval` write `docs/eval/results.json` (committed). The gate fails if a p95 is over its cap, precision@10 is under 0.8, or it was measured on fewer than 10,000 resumes | Measuring inside the gate, in CI | A fair measurement needs the 11k set, real vectors and the model, which CI doesn't have, and takes minutes. Trade-off: the gate trusts the last measurement, so both scripts are rerun whenever search changes |
| Latency caps (p95) | ID 50 ms, keyword 150, NLP 300 (a query never seen, so it includes embedding), similar 300 | NLP cap on repeated queries only | A recruiter's new query is the common case. Similar is a meaning search, so it gets NLP's cap |
| How latency is measured | Through the API in-process (httpx over ASGI), 150 different queries per type, each timed once, after one warm-up of each kind | Service calls only; repeating one query | Includes validation and serialization, and no cache flatters a query. With 30 queries the p95 was just the second-slowest one and swung ±100 ms |
| Embedding threads | `EMBED_THREADS`, default 4, capped at the machine's cores | ONNX default (every core) | Measured: 15 ms per query on 4 threads vs 64 ms on 16. All cores also slowed the database and the app, because the idle threads keep spinning |
| Facet counts | Leave out the match-% clauses when a filter decides the matches | Count with the same query as the page | Counts don't need scores; half the time. Checked identical on 60 real plans. Without a filter the clauses decide what matches, so they stay |
| Meaning pool | 300 (was 500) | 100–750 measured | Precision@10 flat (0.860–0.870); latency grows with the pool; each pooled resume is one Atlas Search clause and a query allows 1,024 |
| Embedding model load | At startup (`warm_embedder`); a failure is logged and the app starts anyway | On the first search | The free host sleeps when idle; the load (~3.7 s) would hit the first recruiter after every wake-up |
