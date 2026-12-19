"""Turns text into vectors for semantic search."""

from typing import Protocol


class Embedder(Protocol):
    @property
    def dim(self) -> int:
        """Vector length; must match the Atlas vector index."""
        ...

    async def embed(self, texts: list[str]) -> list[list[float]]:
        """One unit-length vector per text, in order."""
        ...
