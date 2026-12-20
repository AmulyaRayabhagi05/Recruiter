"""Keyword search: read the query through the knowledge base, search, explain each result.

"aws k8s fintech" is read as the skills aws and kubernetes plus the word "fintech". Known
skills rank by how directly a resume has them; every word is also matched as text (with
KB synonyms), and the hits come back as highlights showing where it matched.
"""

import asyncio
import logging
import re
import time

from app.core.errors import InputValidationError
from app.core.limits import MAX_HIGHLIGHTS, RANK_WINDOW
from app.interfaces.search_repository import SearchRepository
from app.models.search import (
    Facets,
    MatchScore,
    QueryUnderstanding,
    SearchFilters,
    SearchHit,
    SearchPage,
    SearchPlan,
    SearchRequest,
    SearchRow,
    SkillFilter,
    SortOrder,
)
from app.models.skill import Skill, SkillKind
from app.services.kb_graph import term_key
from app.services.kb_service import KbService
from app.services.match_score import Asked, Concept, match_score

logger = logging.getLogger(__name__)

# Words that carry no meaning in a resume search. Without this, "python and aws" would
# match every resume containing "and" (the text clause matches any word).
STOPWORDS = frozenset(
    {"a", "an", "and", "or", "the", "of", "in", "on", "at", "for", "to", "with", "by"}
    | {"from", "as", "is", "are", "be", "who", "has", "have"}
    | {"experience", "experienced", "year", "years", "yrs"}
)

CARD_FIELDS = set(SearchHit.model_fields) - {"match", "highlights"}
_RANK_CURSOR = re.compile(r"m(\d{1,4})")


def exact(values: list[str]) -> list[str]:
    """Exact-match filter values: the search index lower-cases the stored side too."""
    return [v.strip().lower() for v in values]


def meaningful(words: list[str]) -> list[str]:
    return [w for w in words if w not in STOPWORDS]


def card(row: SearchRow, match: MatchScore | None) -> SearchHit:
    return SearchHit(
        **row.model_dump(include=CARD_FIELDS),
        match=match,
        highlights=row.highlights[:MAX_HIGHLIGHTS],
    )


def to_hit(row: SearchRow, asked: Asked, title_categories: dict[str, set[str]]) -> SearchHit:
    return card(row, match_score(asked, row, title_categories))


def by_match(plan: SearchPlan, asked: Asked) -> bool:
    """Relevance results are shown in match % order, so the list never reads 56% above
    78%. Other sorts (newest, experience) keep their own order."""
    return plan.sort is SortOrder.RELEVANCE and asked.asks_anything()


def rank_offset(cursor: str | None) -> int:
    """Where a match-ordered page starts. Its cursor is just an offset into the window."""
    if cursor is None:
        return 0
    found = _RANK_CURSOR.fullmatch(cursor)
    if found is None or int(found[1]) > RANK_WINDOW:
        raise InputValidationError("Invalid cursor")
    return int(found[1])


def by_total(
    scored: list[tuple[SearchRow, MatchScore | None]],
) -> list[tuple[SearchRow, MatchScore | None]]:
    """Highest % first. sorted() is stable, so equal % keep the engine's order."""
    return sorted(scored, key=lambda pair: -(pair[1].total if pair[1] else 0))


def filter_plan(f: SearchFilters, known: dict[str, Skill]) -> SearchPlan:
    """Filters resolved through the KB: "AWS" and "Amazon Web Services" both mean aws."""

    def skill_of(value: str) -> Skill | None:
        return known.get(term_key(value))

    return SearchPlan(
        required_skills=[
            SkillFilter(ids=[s.id] if (s := skill_of(v)) else [], term=term_key(v))
            for v in f.skills
        ],
        categories=[s.id if (s := skill_of(v)) else term_key(v) for v in f.categories],
        cert_skills=[s.id for v in f.certifications if (s := skill_of(v))],
        cert_names=exact([v for v in f.certifications if not skill_of(v)]),
        companies=exact(f.companies),
        titles=exact(f.titles),
        locations=exact(f.locations),
        languages=exact(f.languages),
        min_years=f.min_years,
        max_years=f.max_years,
    )


def required_ids(f: SearchFilters, known: dict[str, Skill]) -> list[str]:
    return [s.id for v in f.skills if (s := known.get(term_key(v)))]


def filter_concepts(plan: SearchPlan, known: dict[str, Skill]) -> list[Concept]:
    by_id = {s.id: s for s in known.values()}
    skills = [
        Concept(by_id[s.ids[0]].name, s.ids[0]) if s.ids else Concept(s.term)
        for s in plan.required_skills
    ]
    categories = [
        Concept(by_id[c].name if c in by_id else c, c, category=True) for c in plan.categories
    ]
    return skills + categories


def asked_of(
    plan: SearchPlan, f: SearchFilters, concepts: list[Concept], words: list[str]
) -> Asked:
    return Asked(
        concepts=concepts,
        words=words,
        titles=plan.titles,
        min_years=f.min_years,
        max_years=f.max_years,
        certifications=bool(f.certifications),
        requirements=bool(f.companies or f.locations or f.languages),
    )


def query_plan(request: SearchRequest, skills: list[Skill], known: dict[str, Skill]) -> SearchPlan:
    f = request.filters
    return filter_plan(f, known).model_copy(
        update={
            "text": " ".join(meaningful(term_key(request.q or "").split())) or None,
            # Required skills rank too: a resume stating them beats one that only
            # implies them, even when browsing without a query.
            "skills": list(dict.fromkeys([s.id for s in skills] + required_ids(f, known))),
            "sort": request.sort,
            "rank_categories": [s.id for s in skills if s.kind is SkillKind.CATEGORY],
        }
    )


class SearchService:
    def __init__(self, repo: SearchRepository, kb: KbService) -> None:
        self._repo = repo
        self._kb = kb

    async def keyword(self, request: SearchRequest) -> SearchPage:
        """One page of keyword results, with facet counts on the first page.

        Raises InputValidationError for a bad cursor, UpstreamError if search is down."""
        started = time.perf_counter()
        skills, words = await self._kb.read_query(request.q) if request.q else ([], [])
        words = meaningful(words)
        f = request.filters
        known = await self._kb.lookup([*f.skills, *f.categories, *f.certifications])
        plan = query_plan(request, skills, known)
        # A category named in the query ("data", "security") is judged by fit, like a
        # category filter, but it ranks instead of filtering.
        concepts = [
            Concept(s.name, s.id, category=s.kind is SkillKind.CATEGORY) for s in skills
        ] + filter_concepts(plan, known)
        asked = asked_of(plan, f, concepts, words)

        ranked = by_match(plan, asked)
        page_of = self._ranked_page if ranked else self._engine_page
        (items, next_cursor), (total, facets) = await asyncio.gather(
            page_of(plan, asked, request),
            self._counts(plan, first_page=request.cursor is None),
        )
        logger.info(
            "search.keyword",
            extra={
                "results": len(items),
                "ranked": ranked,
                "total": total,
                "skills": len(skills),
                "words": len(words),
                "filters": len(f.model_dump(exclude_defaults=True)),
                "latency_ms": round((time.perf_counter() - started) * 1000, 1),
            },
        )
        return SearchPage(
            items=items,
            next_cursor=next_cursor,
            total=total,
            facets=facets,
            ranked_top=RANK_WINDOW if ranked else None,
            understood=QueryUnderstanding(skills=[s.id for s in skills], words=words),
        )

    async def _engine_page(
        self, plan: SearchPlan, asked: Asked, request: SearchRequest
    ) -> tuple[list[SearchHit], str | None]:
        rows = await self._repo.search(plan, request.limit + 1, request.cursor)
        # One extra row tells us whether there is a next page, without counting.
        page, has_more = rows[: request.limit], len(rows) > request.limit
        title_categories = await self._title_categories(asked, page)
        hits = [to_hit(row, asked, title_categories) for row in page]
        return hits, page[-1].token if has_more else None

    async def _ranked_page(
        self, plan: SearchPlan, asked: Asked, request: SearchRequest
    ) -> tuple[list[SearchHit], str | None]:
        """Score the engine's best RANK_WINDOW and serve them highest % first.

        Scoring the window on every page (rather than caching it) keeps the service
        stateless; the cost is measured in docs/indexing.md."""
        start = rank_offset(request.cursor)
        rows = await self._repo.search(plan, RANK_WINDOW, None)
        title_categories = await self._title_categories(asked, rows)
        ranked = by_total([(row, match_score(asked, row, title_categories)) for row in rows])
        end = start + request.limit
        # Cards (the costlier part) only for the page shown.
        page = [card(row, match) for row, match in ranked[start:end]]
        return page, f"m{end}" if end < len(ranked) else None

    async def _title_categories(self, asked: Asked, page: list[SearchRow]) -> dict[str, set[str]]:
        # Only when a category was asked for, and one KB lookup for the whole page.
        if not asked.categories:
            return {}
        return await self._kb.categories_in([j.title for row in page for j in row.jobs])

    async def _counts(self, plan: SearchPlan, first_page: bool) -> tuple[int | None, Facets | None]:
        # Counts only on the first page: they don't change while paging, and each costs
        # a second search.
        if not first_page:
            return None, None
        return await self._repo.facets(plan)
