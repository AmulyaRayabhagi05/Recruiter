"""What the search service needs from the search engine. Atlas Search implements it;
unit tests fake it."""

from typing import Protocol

from app.models.search import Facets, SearchPlan, SearchRow


class SearchRepository(Protocol):
    async def search(self, plan: SearchPlan, limit: int, after: str | None) -> list[SearchRow]:
        """Up to `limit` matches in `plan.sort` order, after the row whose token is `after`.

        Raises InputValidationError for a token we didn't issue, UpstreamError when the
        search engine fails."""
        ...

    async def facets(self, plan: SearchPlan) -> tuple[int, Facets]:
        """(how many resumes match, facet counts over all of them)."""
        ...
