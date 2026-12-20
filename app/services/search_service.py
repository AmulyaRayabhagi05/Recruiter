"""Keyword search: read the query through the knowledge base, search, explain each result.

"aws k8s fintech" is read as the skills aws and kubernetes plus the word "fintech". What
was asked becomes the match-% clauses (app/services/match_score.py); the search engine
scores every result by them, so relevance order is match % order on every page. The
results shown are explained by the same clauses, and highlights show where words matched.
"""

import asyncio
import logging
import time

from app.core.errors import InputValidationError
from app.core.limits import MAX_HIGHLIGHTS
from app.interfaces.search_repository import SearchRepository
from app.models.search import (
    Facets,
    MatchScore,
    QueryUnderstanding,
    ScoreClause,
    SearchFilters,
    SearchHit,
    SearchPage,
    SearchPlan,
    SearchRequest,
    SearchRow,
    SkillFilter,
    SortOrder,
    TextHits,
)
from app.models.skill import Skill, SkillKind
from app.services.kb_graph import term_key
from app.services.kb_service import KbService
from app.services.match_score import Asked, Concept, explain, score_clauses, text_tests

logger = logging.getLogger(__name__)

# Words that carry no meaning in a resume search. Without this, "python and aws" would
# match every resume containing "and" (the text clause matches any word).
STOPWORDS = frozenset(
    {"a", "an", "and", "or", "the", "of", "in", "on", "at", "for", "to", "with", "by"}
    | {"from", "as", "is", "are", "be", "who", "has", "have"}
    | {"experience", "experienced", "year", "years", "yrs"}
)

CARD_FIELDS = set(SearchHit.model_fields) - {"match", "highlights"}
# Engine score vs the explained total: they come from the same clauses, so a gap means a
# bug (or float rounding at a .5 boundary). Logged, never shown.
DRIFT_TOLERANCE = 0.51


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
    return filter_plan(request.filters, known).model_copy(
        update={
            "text": " ".join(meaningful(term_key(request.q or "").split())) or None,
            "skills": [s.id for s in skills],
            "sort": request.sort,
        }
    )


def check_min_match(request: SearchRequest, clauses: list[ScoreClause]) -> None:
    if request.min_match is not None and (request.sort is not SortOrder.RELEVANCE or not clauses):
        raise InputValidationError(
            "min_match needs relevance sort and a query or filters to score against"
        )


def at_least(
    cards: list[SearchHit], min_match: int | None, next_cursor: str | None
) -> tuple[list[SearchHit], str | None]:
    """Results at or above `min_match`. They come highest % first, so the first one
    below the bar ends the list (no further pages)."""
    if min_match is None:
        return cards, next_cursor
    keep = [c for c in cards if c.match and c.match.total >= min_match]
    return keep, next_cursor if len(keep) == len(cards) else None


def with_highlights(row: SearchRow, hits: TextHits | None) -> SearchRow:
    return row.model_copy(update={"highlights": hits.highlights}) if hits else row


def keys_of(hits: TextHits | None) -> set[str]:
    return hits.keys if hits else set()


def drifted(row: SearchRow, match: MatchScore | None) -> bool:
    return bool(match and row.score is not None and abs(row.score - match.total) > DRIFT_TOLERANCE)


class SearchService:
    def __init__(self, repo: SearchRepository, kb: KbService) -> None:
        self._repo = repo
        self._kb = kb

    async def keyword(self, request: SearchRequest) -> SearchPage:
        """One page of keyword results, with facet counts on the first page.

        Raises InputValidationError for a bad cursor or a min_match with nothing to score,
        UpstreamError if search is down."""
        started = time.perf_counter()
        skills, words = await self._kb.read_query(request.q) if request.q else ([], [])
        words = meaningful(words)
        f = request.filters
        known = await self._kb.lookup([*f.skills, *f.categories, *f.certifications])
        plan = query_plan(request, skills, known)
        # A category named in the query ("data", "security") is judged by fit, like a
        # category filter, but it scores instead of filtering.
        concepts = [
            Concept(s.name, s.id, category=s.kind is SkillKind.CATEGORY) for s in skills
        ] + filter_concepts(plan, known)
        asked = asked_of(plan, f, concepts, words)
        clauses = score_clauses(asked)
        check_min_match(request, clauses)
        plan = plan.model_copy(update={"scoring": clauses})

        (items, next_cursor), (total, facets) = await asyncio.gather(
            self._page(plan, asked, request),
            self._counts(plan, first_page=request.cursor is None),
        )
        logger.info(
            "search.keyword",
            extra={
                "results": len(items),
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
            understood=QueryUnderstanding(skills=[s.id for s in skills], words=words),
        )

    async def _page(
        self, plan: SearchPlan, asked: Asked, request: SearchRequest
    ) -> tuple[list[SearchHit], str | None]:
        rows = await self._repo.search(plan, request.limit + 1, request.cursor)
        # One extra row tells us whether there is a next page, without counting.
        page, has_more = rows[: request.limit], len(rows) > request.limit
        hits = await self._repo.text_hits([r.id for r in page], text_tests(plan.scoring))
        page = [with_highlights(r, hits.get(r.id)) for r in page]
        matches = [explain(asked, plan.scoring, r, keys_of(hits.get(r.id))) for r in page]
        if drift := sum(drifted(r, m) for r, m in zip(page, matches, strict=True)):
            logger.warning("search.score_drift", extra={"results": drift})
        cards = [card(r, m) for r, m in zip(page, matches, strict=True)]
        return at_least(cards, request.min_match, page[-1].token if has_more else None)

    async def _counts(self, plan: SearchPlan, first_page: bool) -> tuple[int | None, Facets | None]:
        # Counts only on the first page: they don't change while paging, and each costs
        # a second search.
        if not first_page:
            return None, None
        return await self._repo.facets(plan)
