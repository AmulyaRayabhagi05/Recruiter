"""Measure keyword search with Atlas Search vs the same question without it.

    python -m scripts.search_benchmark --uri "mongodb://localhost:27018/?directConnection=true"
    python -m scripts.search_benchmark --count 2000 --runs 10

Without a search index the closest MongoDB can do is a case-insensitive regex over every
text field: a full scan that also can't use synonyms, rank, or tolerate typos. Drops and
reseeds a throwaway local database (cloud is always refused), then rewrites the search
section of docs/indexing.md. Searches go through the real service and query builders.
"""

import argparse
import asyncio
import re
import statistics
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pymongo.asynchronous.collection import AsyncCollection

from app.adapters.hash_embedder import HashEmbedder
from app.core.logging import configure_logging
from app.models.search import SearchFilters, SearchPlan, SearchRequest, SimilarRequest
from app.repositories.indexes import (
    EMBEDDING_DIM,
    RESUME_SEARCH_INDEX,
    ensure_indexes,
    ensure_search_indexes,
    wait_until_searchable,
)
from app.repositories.mongo import RESUMES, Document
from app.repositories.resume_repository import MongoResumeRepository
from app.repositories.search_repository import (
    TEXT_PATHS,
    MongoSearchRepository,
    compound,
    search_stage,
)
from app.repositories.skill_repository import MongoKbCandidateRepository, MongoSkillRepository
from app.services.embedding_service import embed_stale
from app.services.kb_core import core_skills
from app.services.kb_service import KbService
from app.services.search_service import SearchService
from scripts.db_target import LOCAL_URI, is_cloud, open_db
from scripts.seed_resumes import seed

DOC = Path(__file__).parents[1] / "docs" / "indexing.md"
START, END = "<!-- search-bench:start -->", "<!-- search-bench:end -->"
PAGE = 21
INDEX_WAIT_S = 600


@dataclass
class Timing:
    median_ms: float
    p95_ms: float


async def timed(run: Callable[[], Awaitable[Any]], runs: int) -> Timing:
    await run()  # warm-up
    times = []
    for _ in range(runs):
        start = time.perf_counter()
        await run()
        times.append((time.perf_counter() - start) * 1000)
    p95 = statistics.quantiles(times, n=20)[18] if runs >= 20 else max(times)
    return Timing(statistics.median(times), p95)


def regex_any_field(word: str) -> Document:
    pattern = {"$regex": rf"\b{re.escape(word)}\b", "$options": "i"}
    return {"$or": [{path: pattern} for path in TEXT_PATHS]}


def comparisons(
    col: AsyncCollection[Document],
) -> list[tuple[str, Callable[[], Awaitable[Any]], Callable[[], Awaitable[Any]]]]:
    """(question, with Atlas Search, without it). Each answers what a results page needs:
    the first 20 and how many match in total. (Without the total, a scan for a common word
    can stop after 20 hits, unranked, and look misleadingly fast.)"""

    async def search(plan: SearchPlan) -> int:
        page = await (await col.aggregate([search_stage(plan, None), {"$limit": PAGE}])).to_list()
        meta = {"index": RESUME_SEARCH_INDEX, **compound(plan), "count": {"type": "total"}}
        [counted] = await (await col.aggregate([{"$searchMeta": meta}])).to_list()
        total: int = counted["count"]["total"]
        return len(page) + total

    async def scan(query: Document, sort: list[tuple[str, int]] | None = None) -> int:
        cursor = col.find(query, {"embedding": 0})
        page = await (cursor.sort(sort) if sort else cursor).limit(PAGE).to_list()
        return len(page) + await col.count_documents(query)

    newest = [("updated_at", -1)]
    browse = {"skill_categories": "cloud", "years_experience": {"$gte": 5}}
    company = {"jobs.company": {"$regex": "^umbrella$", "$options": "i"}}
    return [
        (
            "Text: `kubernetes` anywhere",
            lambda: search(SearchPlan(text="kubernetes")),
            lambda: scan(regex_any_field("kubernetes")),
        ),
        (
            "Text: `python aws engineer` (any word)",
            lambda: search(SearchPlan(text="python aws engineer")),
            lambda: scan({"$or": [regex_any_field(w) for w in ("python", "aws", "engineer")]}),
        ),
        (
            "Browse: category cloud, 5+ years, newest",
            lambda: search(SearchPlan(categories=["cloud"], min_years=5)),
            lambda: scan(browse, newest),
        ),
        (
            "Exact company (any case), newest",
            lambda: search(SearchPlan(companies=["umbrella"])),
            lambda: scan(company, newest),
        ),
    ]


def service_cases() -> list[tuple[str, str, SearchRequest, bool]]:
    """(name, keyword or nlp, request, measure its second page instead of the first)."""
    cloud_5y = SearchFilters(categories=["cloud"], min_years=5)
    senior = "senior python engineer in austin, 5+ years"
    return [
        ("`k8s` (synonym) + facets", "keyword", SearchRequest(q="k8s"), False),
        (
            "`python and aws engineer` + facets",
            "keyword",
            SearchRequest(q="python and aws engineer"),
            False,
        ),
        (
            "Filters only: cloud, 5+ years + facets",
            "keyword",
            SearchRequest(filters=cloud_5y),
            False,
        ),
        ("`cloud`, page 2 (no facets)", "keyword", SearchRequest(q="cloud"), True),
        (
            "NLP `data scientist machine learning` + facets",
            "nlp",
            SearchRequest(q="data scientist machine learning"),
            False,
        ),
        (f"NLP `{senior}` + facets", "nlp", SearchRequest(q=senior), False),
        (
            "NLP `aws certified devops engineer`, page 2",
            "nlp",
            SearchRequest(q="aws certified devops engineer"),
            True,
        ),
    ]


async def run_service(
    service: SearchService, kind: str, request: SearchRequest, page_two: bool
) -> Callable[[], Awaitable[Any]]:
    search = service.nlp if kind == "nlp" else service.keyword
    if page_two:
        first = await search(request)
        request = request.model_copy(update={"cursor": first.next_cursor})
    return lambda: search(request)


async def similar_case(
    service: SearchService, col: AsyncCollection[Document]
) -> Callable[[], Awaitable[Any]]:
    some = await col.find_one({}, {"_id": 1})
    if some is None:
        raise SystemExit("No resumes to find similar ones for")
    return lambda: service.similar(str(some["_id"]), SimilarRequest())


def _ms(t: Timing) -> str:
    return f"{t.median_ms:.1f} / {t.p95_ms:.1f} ms"


def render(
    count: int, runs: int, rows: list[tuple[str, Timing, Timing]], svc: list[tuple[str, Timing]]
) -> str:
    lines = [
        START,
        f"_Generated by `python -m scripts.search_benchmark` on {count:,} synthetic resumes, "
        f"{runs} runs each, local Atlas in Docker. Client-side wall clock. Each answer is a "
        "page of 20 plus the total count, as a results page needs._",
        "",
        "| Question | Atlas Search (median / p95) | Regex scan, no search index | Speed-up |",
        "|---|---|---|---|",
    ]
    lines += [
        f"| {name} | {_ms(idx)} | {_ms(scan)} | **{scan.median_ms / idx.median_ms:.0f}x** |"
        for name, idx, scan in rows
    ]
    lines += [
        "",
        "**Whole search** (`SearchService`: KB lookup, search, highlights, match %, facets "
        "on page 1; NLP adds phrase reading and the exact vector search for meaning, with "
        "query vectors cached after the first call, which costs ~50 ms with bge-small):",
        "",
        "| Request | Median / p95 |",
        "|---|---|",
    ]
    lines += [f"| {name} | {_ms(t)} |" for name, t in svc]
    lines.append(END)
    return "\n".join(lines)


async def prepare(args: argparse.Namespace) -> None:
    client, db = open_db(args)
    await client.drop_database(args.db)
    await client.close()
    await seed(args)
    client, db = open_db(args)
    try:
        skills = MongoSkillRepository(db)
        await skills.replace_all(list(core_skills().values()))
        await skills.save_synonyms(list(core_skills().values()))
        # Fake vectors (fast to make): vector search costs the same whatever they mean.
        await embed_stale(MongoResumeRepository(db), HashEmbedder(EMBEDDING_DIM), batch=500)
        await ensure_indexes(db)
        await ensure_search_indexes(db)
        await wait_until_searchable(db, args.count, INDEX_WAIT_S)
    finally:
        await client.close()


async def main(args: argparse.Namespace) -> None:
    if is_cloud(args.uri):
        raise SystemExit("The benchmark drops its database: local only")
    await prepare(args)
    client, db = open_db(args)
    try:
        col = db[RESUMES]
        rows = [
            (name, await timed(with_index, args.runs), await timed(without, args.runs))
            for name, with_index, without in comparisons(col)
        ]
        resumes = MongoResumeRepository(db)
        kb = KbService(MongoSkillRepository(db), MongoKbCandidateRepository(db), resumes)
        service = SearchService(MongoSearchRepository(db), kb, HashEmbedder(EMBEDDING_DIM), resumes)
        svc = [
            (name, await timed(await run_service(service, kind, req, page_two), args.runs))
            for name, kind, req, page_two in service_cases()
        ]
        svc.append(
            ("Similar resumes (5)", await timed(await similar_case(service, col), args.runs))
        )
    finally:
        await client.close()

    text = DOC.read_text(encoding="utf-8")
    report = render(args.count, args.runs, rows, svc)
    if START in text:
        text = text.split(START)[0] + report + text.split(END)[1]
    else:
        text += f"\n## Results: keyword search with vs without Atlas Search\n\n{report}\n"
    DOC.write_bytes(text.encode("utf-8"))
    print(report)  # noqa: T201  (CLI output)


if __name__ == "__main__":
    configure_logging("WARNING")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--uri", default=LOCAL_URI)
    parser.add_argument("--db", default="recruiter_search_bench")
    parser.add_argument("--allow-cloud", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--count", type=int, default=11_000)
    parser.add_argument("--runs", type=int, default=30)
    parser.add_argument("--seed", type=int, default=42)
    asyncio.run(main(parser.parse_args()))
