"""Turns text into vectors for semantic search."""

from typing import Protocol


class Embedder(Protocol):
    @property
    def dim(self) -> int:
        """Vector length; must match the Atlas vector index."""
        ...

    @property
    def name(self) -> str:
        """Which model made a vector. Stored beside it, so vectors from another model
        (which can't be compared with these) are found and re-made."""
        ...

    async def embed(self, texts: list[str]) -> list[list[float]]:
        """One unit-length vector per text (resumes, the passages searched), in order."""
        ...

    async def embed_query(self, text: str) -> list[float]:
        """A unit-length vector for a short search query, comparable with `embed`'s."""
        ...
