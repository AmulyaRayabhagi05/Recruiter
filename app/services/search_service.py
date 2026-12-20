"""Keyword search: read the query through the knowledge base, search, explain each result.

"aws k8s fintech" is read as the skills aws and kubernetes plus the word "fintech". Known
skills rank by how directly a resume has them; every word is also matched as text (with
KB synonyms), and the hits come back as highlights showing where it matched.
"""

import asyncio
import logging
import time

from app.core.limits import MAX_HIGHLIGHTS
from app.interfaces.search_repository import SearchRepository
from app.models.search import (
    Facets,
    QueryUnderstanding,
    SearchFilters,
    SearchHit,
    SearchPage,
    SearchPlan,
    SearchRequest,
    SearchRow,
    SkillFilter,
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


def exact(values: list[str]) -> list[str]:
    """Exact-match filter values: the search index lower-cases the stored side too."""
    return [v.strip().lower() for v in values]


def meaningful(words: list[str]) -> list[str]:
    return [w for w in words if w not in STOPWORDS]


def to_hit(row: SearchRow, asked: Asked, title_categories: dict[str, set[str]]) -> SearchHit:
    return SearchHit(
        **row.model_dump(include=CARD_FIELDS),
        match=match_score(asked, row, title_categories),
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

        rows, (total, facets) = await asyncio.gather(
            self._repo.search(plan, request.limit + 1, request.cursor),
            self._counts(plan, first_page=request.cursor is None),
        )
        # One extra row tells us whether there is a next page, without counting.
        page, has_more = rows[: request.limit], len(rows) > request.limit
        title_categories = await self._title_categories(asked, page)
        logger.info(
            "search.keyword",
            extra={
                "results": len(page),
                "total": total,
                "skills": len(skills),
                "words": len(words),
                "filters": len(f.model_dump(exclude_defaults=True)),
                "latency_ms": round((time.perf_counter() - started) * 1000, 1),
            },
        )
        return SearchPage(
            items=[to_hit(row, asked, title_categories) for row in page],
            next_cursor=page[-1].token if has_more else None,
            total=total,
            facets=facets,
            understood=QueryUnderstanding(skills=[s.id for s in skills], words=words),
        )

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
