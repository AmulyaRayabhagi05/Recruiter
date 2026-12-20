"""Search engine stand-in for unit tests: records what it was asked, returns set rows.

Matching itself is Atlas Search's job and is tested against local Atlas in
tests/integration/test_search_repository.py; here we test what the service does with it.
"""

from datetime import UTC, datetime

from app.models.search import FacetBucket, Facets, Highlight, SearchPlan, SearchRow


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


class FakeSearchRepository:
    def __init__(self, rows: list[SearchRow] | None = None) -> None:
        self.rows = rows or []
        self.plans: list[SearchPlan] = []
        self.calls: list[tuple[int, str | None]] = []
        self.facet_calls = 0

    async def search(self, plan: SearchPlan, limit: int, after: str | None) -> list[SearchRow]:
        self.plans.append(plan)
        self.calls.append((limit, after))
        start = next((i + 1 for i, r in enumerate(self.rows) if r.token == after), 0)
        return self.rows[start : start + limit]

    async def facets(self, plan: SearchPlan) -> tuple[int, Facets]:
        self.facet_calls += 1
        return len(self.rows), Facets(categories=[FacetBucket(value="cloud", count=len(self.rows))])
