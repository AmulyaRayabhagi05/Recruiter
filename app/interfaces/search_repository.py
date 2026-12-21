"""What the search service needs from the search engine. Atlas Search implements it;
unit tests fake it."""

from typing import Protocol

from app.models.search import FacetBucket, Facets, ScoreTest, SearchPlan, SearchRow, TextHits


class SearchRepository(Protocol):
    async def search(self, plan: SearchPlan, limit: int, after: str | None) -> list[SearchRow]:
        """Up to `limit` matches in `plan.sort` order, after the row whose token is `after`.

        Raises InputValidationError for a token we didn't issue, UpstreamError when the
        search engine fails."""
        ...

    async def facets(self, plan: SearchPlan) -> tuple[int, Facets]:
        """(how many resumes match, facet counts over all of them)."""
        ...

    async def text_hits(self, ids: list[str], tests: list[ScoreTest]) -> dict[str, TextHits]:
        """For each of these resumes, the text `tests` it meets (as the search ranked
        them) and highlights of the asked words. Explains the results shown."""
        ...

    async def closest(
        self, vector: list[float], plan: SearchPlan, limit: int
    ) -> list[tuple[str, float]]:
        """The `limit` resumes closest in meaning to `vector` among those the plan's
        filters may allow: (id, cosine similarity), closest first. Raises UpstreamError."""
        ...

    async def known_place(self, candidates: list[str]) -> str | None:
        """The first candidate that some resume's location contains, if any."""
        ...

    async def vocabulary(self) -> dict[str, list[FacetBucket]]:
        """The commonest skill ids, current titles and locations across all resumes,
        by kind ("skill", "title", "location"), commonest first. Raises UpstreamError."""
        ...
