"""Search engine stand-in for unit tests: records what it was asked, returns set rows.

Matching itself is Atlas Search's job and is tested against local Atlas in
tests/integration/test_search_repository.py; here we test what the service does with it.
Text is faked with highlights: a row "contains" the words its highlights hit, and words
in its job titles. Relevance orders rows by the match-% clauses, as the engine does.
"""

from datetime import UTC, datetime

from app.models.search import (
    FacetBucket,
    Facets,
    Highlight,
    ScoreTest,
    SearchPlan,
    SearchRow,
    SortOrder,
    TextHits,
    TextWhere,
)
from app.services.kb_graph import term_key
from app.services.match_score import met

WORK = {"experience", "projects"}


def row(n: int, **fields: object) -> SearchRow:
    base: dict[str, object] = {
        "id": f"{n:024x}",
        "name": f"Person {n}",
        "updated_at": datetime(2026, 1, n % 28 + 1, tzinfo=UTC),
        "token": f"tok{n}",
    }
    return SearchRow.model_validate(base | fields)


def highlight(section: str, *hits: str) -> Highlight:
    return Highlight(section=section, snippet=" ".join(hits), hits=list(hits))


def words_in(r: SearchRow, where: TextWhere) -> set[str]:
    titles = {
        TextWhere.TITLE_NOW: [r.titles.now or ""],
        TextWhere.TITLE_BEFORE: [r.titles.before or ""],
        TextWhere.TITLE_OLDER: r.titles.older,
    }
    if where in titles:
        return {w for t in titles[where] for w in term_key(t).split()}
    shown = [h for h in r.highlights if where is TextWhere.ANYWHERE or h.section in WORK]
    return {w for h in shown for hit in h.hits for w in term_key(hit).split()}


def keys_for(r: SearchRow, tests: list[ScoreTest]) -> set[str]:
    return {t.key for t in tests if set(t.value.split()) <= words_in(r, t.where)}


class FakeSearchRepository:
    def __init__(
        self,
        rows: list[SearchRow] | None = None,
        nearest: list[tuple[str, float]] | None = None,
        places: set[str] | None = None,
    ) -> None:
        self.rows = rows or []
        self.nearest = nearest or []  # what closest() returns: (id, cosine), closest first
        self.places = places or set()  # locations known_place() recognises
        self.vectors: list[list[float]] = []
        self.plans: list[SearchPlan] = []
        self.calls: list[tuple[int, str | None]] = []
        self.facet_calls = 0
        self.text_checks: list[list[ScoreTest]] = []
        self.vocabulary_calls = 0

    async def search(self, plan: SearchPlan, limit: int, after: str | None) -> list[SearchRow]:
        self.plans.append(plan)
        self.calls.append((limit, after))
        rows = [r for r in self.rows if r.id not in plan.exclude_ids]
        if plan.scoring and plan.sort is SortOrder.RELEVANCE:
            rows = sorted(rows, key=lambda r: -self._score(plan, r))  # stable, like the engine
        start = next((i + 1 for i, r in enumerate(rows) if r.token == after), 0)
        return rows[start : start + limit]

    def _score(self, plan: SearchPlan, r: SearchRow) -> float:
        tests = [t for c in plan.scoring for t in [*c.must, *c.must_not]]
        keys = keys_for(r, tests)
        return sum(c.points for c in plan.scoring if met(c, r, keys))

    async def text_hits(self, ids: list[str], tests: list[ScoreTest]) -> dict[str, TextHits]:
        self.text_checks.append(tests)
        return {
            r.id: TextHits(keys=keys_for(r, tests), highlights=r.highlights)
            for r in self.rows
            if r.id in ids
        }

    async def facets(self, plan: SearchPlan) -> tuple[int, Facets]:
        self.facet_calls += 1
        return len(self.rows), Facets(categories=[FacetBucket(value="cloud", count=len(self.rows))])

    async def closest(
        self, vector: list[float], plan: SearchPlan, limit: int
    ) -> list[tuple[str, float]]:
        self.vectors.append(vector)
        return self.nearest[:limit]

    async def known_place(self, candidates: list[str]) -> str | None:
        return next((c for c in candidates if c in self.places), None)

    async def vocabulary(self) -> dict[str, list[FacetBucket]]:
        self.vocabulary_calls += 1
        counts: dict[str, dict[str, int]] = {"skill": {}, "title": {}, "location": {}}
        for r in self.rows:
            # Titles and places lower-cased, as the token index stores them.
            values = {
                "skill": r.skills,
                "title": [(r.titles.now or "").lower()],
                "location": [(r.location or "").lower()],
            }
            for kind, found in values.items():
                for value in filter(None, found):
                    counts[kind][value] = counts[kind].get(value, 0) + 1
        return {
            kind: [
                FacetBucket(value=v, count=c) for v, c in sorted(found.items(), key=lambda x: -x[1])
            ]
            for kind, found in counts.items()
        }
