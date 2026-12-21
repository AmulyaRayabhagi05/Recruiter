"""Latency of every search a recruiter can run, through the real API, on the full set.

    python -m scripts.benchmark --uri "mongodb://localhost:27018/?directConnection=true" \\
        --db recruiter_eval --embedder fastembed

Runs the FastAPI app in-process (httpx over ASGI: routing, validation, serialization and
the services, all but the network) against an existing database. Read only: nothing is
seeded or dropped, so point it at the 11k eval copy with real vectors. Writes p50/p95 per
search type to docs/eval/results.json (the gate checks them) and a table to
docs/report.md.
"""

import argparse
import asyncio
import os
import random
import time
from collections.abc import Awaitable, Callable
from typing import Any

import httpx

from app.core.config import EmbedderKind, get_settings
from app.core.logging import configure_logging
from app.repositories.mongo import RESUMES
from scripts.db_target import add_target_args, open_db
from scripts.relevance_eval import LABELS, write_between
from scripts.results import REPORT, Timing, save
from scripts.synthetic_resumes import TRACKS

MARKERS = ("<!-- latency:start -->", "<!-- latency:end -->")
CONCURRENT = 10  # recruiters searching at the same moment
Request = Callable[[httpx.AsyncClient], Awaitable[httpx.Response]]


def job_requirements(count: int, seed: int = 7) -> list[dict[str, Any]]:
    """Job descriptions as recruiters would leave them after reading: a track's title, 4-6
    required skills, 0-3 nice-to-haves, often years, sometimes a place."""
    rng = random.Random(seed)  # noqa: S311 (test data, not secret)
    out = []
    for _ in range(count):
        track = rng.choice(list(TRACKS.values()))
        skills = rng.sample(track.skills, min(len(track.skills), rng.randint(4, 9)))
        cut = rng.randint(4, min(6, len(skills)))
        out.append(
            {
                "title": rng.choice(("", "Senior ", "Lead ")) + track.title,
                "skills": skills[:cut],
                "nice_to_have": skills[cut : cut + 3],
                "min_years": rng.choice((None, 2, 3, 5, 8)),
                "locations": rng.choice(([], [], ["Austin"], ["New York"])),
            }
        )
    return out


def cases(ids: list[str]) -> dict[str, list[Request]]:
    """Each case: many different requests (different ids and queries, so no cache flatters
    the numbers), timed one by one. `nlp_new` is every query's first call (its vector isn't
    cached yet); `nlp` repeats them, as paging and refining do."""
    # Each labelled query five ways (endings no filter or skill reads), so every kind has
    # 150 queries it has never seen: with 30, the p95 was just the second-slowest query.
    endings = ("", " resume", " profile", " cv", " candidates")
    queries = [label.q + end for end in endings for label in LABELS]

    def get(rid: str) -> Request:
        return lambda http: http.get(f"/api/v1/resumes/{rid}")

    def post(path: str, body: dict[str, Any]) -> Request:
        return lambda http: http.post(f"/api/v1{path}", json=body)

    return {
        "id": [get(rid) for rid in ids],
        "keyword": [post("/search/keyword", {"q": q}) for q in queries],
        "keyword_100": [post("/search/keyword", {"q": q, "limit": 100}) for q in queries],
        "nlp_new": [post("/search/nlp", {"q": q}) for q in queries],
        "nlp": [post("/search/nlp", {"q": q}) for q in queries],
        "similar": [post(f"/resumes/{rid}/similar", {}) for rid in ids],
        "job": [post("/jobs/match", {"requirements": r}) for r in job_requirements(len(queries))],
    }


def warm_up(ids: list[str]) -> list[Request]:
    """One of each kind first, with queries the cases don't use: the embedding model loads
    on its first query (seconds, once per process), which no recruiter's search should be
    charged with, while the cases' own queries stay unseen."""
    body = {"q": "warm up the engine"}
    return [
        lambda http: http.get(f"/api/v1/resumes/{ids[0]}"),
        lambda http: http.post("/api/v1/search/keyword", json=body),
        lambda http: http.post("/api/v1/search/nlp", json=body),
        lambda http: http.post(f"/api/v1/resumes/{ids[0]}/similar", json={}),
        lambda http: http.post("/api/v1/jobs/match", json={"requirements": {"skills": ["go"]}}),
    ]


async def time_each(http: httpx.AsyncClient, requests: list[Request]) -> list[float]:
    times = []
    for request in requests:
        start = time.perf_counter()
        response = await request(http)
        times.append((time.perf_counter() - start) * 1000)
        response.raise_for_status()  # a fast error is not a fast search
    return times


async def time_together(http: httpx.AsyncClient, requests: list[Request]) -> list[float]:
    """Each request's own latency while CONCURRENT of them run at once."""

    async def one(request: Request) -> float:
        start = time.perf_counter()
        (await request(http)).raise_for_status()
        return (time.perf_counter() - start) * 1000

    times: list[float] = []
    for i in range(0, len(requests), CONCURRENT):
        times += await asyncio.gather(*(one(r) for r in requests[i : i + CONCURRENT]))
    return times


async def sample_ids(args: argparse.Namespace) -> tuple[list[str], int]:
    client, db = open_db(args)  # refuses the cloud without --allow-cloud
    try:
        count = await db[RESUMES].count_documents({})
        ids = [str(d["_id"]) async for d in db[RESUMES].find({}, {"_id": 1})]
    finally:
        await client.close()
    if not ids:
        raise SystemExit("No resumes: load or seed the database first")
    picked = random.Random(args.seed).sample(ids, min(args.ids, len(ids)))  # noqa: S311 (not secret)
    return picked, count


def use_database(args: argparse.Namespace) -> None:
    """Point the app's settings at the benchmark database. Env vars beat .env, and the
    ingest worker stays off so only searches use the CPU."""
    os.environ |= {
        "MONGODB_URI": args.uri,
        "MONGODB_DB": args.db,
        "WORKER_ENABLED": "false",
        "LOG_LEVEL": "WARNING",
    }
    if args.embedder:
        os.environ["EMBEDDER"] = args.embedder
    get_settings.cache_clear()


async def measure(args: argparse.Namespace) -> tuple[dict[str, Timing], int, str]:
    ids, count = await sample_ids(args)
    use_database(args)
    from app.main import create_app, lifespan  # after the settings point at the benchmark db

    app = create_app()
    timings: dict[str, Timing] = {}
    async with lifespan(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://bench") as http:
            all_cases = cases(ids)
            await time_each(http, warm_up(ids))
            for name, requests in all_cases.items():
                timings[name] = Timing.of(await time_each(http, requests))
            together = await time_together(http, all_cases["nlp"])
            timings["nlp_concurrent"] = Timing.of(together)
        embedder: str = app.state.embedder.name
    return timings, count, embedder


ROWS = {
    "id": "ID lookup (`GET /resumes/{id}`)",
    "keyword": "Keyword search, page of 20 + facets",
    "keyword_100": "Keyword search, page of 100 (the cap) + facets",
    "nlp_new": "NLP search, a query seen for the first time (embeds it)",
    "nlp": "NLP search, a repeated query (vector cached)",
    "nlp_concurrent": f"NLP search, {CONCURRENT} recruiters at once (each request's time)",
    "similar": "Similar resumes (5)",
    "job": "Job matching (a job description's requirements)",
}


def render(timings: dict[str, Timing], count: int, embedder: str) -> str:
    lines = [
        f"_Generated by `python -m scripts.benchmark` on {count:,} resumes, embedder "
        f"`{embedder}`, local Atlas in Docker, app in-process (no network)._",
        "",
        "| Request | Median | p95 |",
        "|---|---|---|",
    ]
    lines += [
        f"| {ROWS[name]} | {t.median_ms:.0f} ms | {t.p95_ms:.0f} ms |"
        for name, t in timings.items()
    ]
    return "\n".join(lines)


async def main(args: argparse.Namespace) -> None:
    timings, count, embedder = await measure(args)
    save(
        "latency",
        {
            "resumes": count,
            "embedder": embedder,
            "p95_ms": {name: round(t.p95_ms, 1) for name, t in timings.items()},
            "median_ms": {name: round(t.median_ms, 1) for name, t in timings.items()},
        },
    )
    report = render(timings, count, embedder)
    write_between(REPORT, report, *MARKERS)
    print(report)  # noqa: T201  (CLI output)


if __name__ == "__main__":
    configure_logging("WARNING")
    parser = argparse.ArgumentParser(description=__doc__)
    add_target_args(parser)
    parser.add_argument("--embedder", choices=[k.value for k in EmbedderKind])
    parser.add_argument("--ids", type=int, default=50, help="resumes to look up / find alike")
    parser.add_argument("--seed", type=int, default=42)
    asyncio.run(main(parser.parse_args()))
