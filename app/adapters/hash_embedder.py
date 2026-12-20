"""Deterministic fake embeddings for local/mock: same text -> same unit vector.

No model download, no meaning: similar texts are NOT close. Good for exercising the
pipeline and the vector index; never for judging search quality.
"""

import hashlib
import math


class HashEmbedder:
    def __init__(self, dim: int) -> None:
        self._dim = dim

    @property
    def dim(self) -> int:
        return self._dim

    @property
    def name(self) -> str:
        return f"hash-{self._dim}"

    async def embed(self, texts: list[str]) -> list[list[float]]:
        return [self._one(t) for t in texts]

    async def embed_query(self, text: str) -> list[float]:
        return self._one(text)

    def _one(self, text: str) -> list[float]:
        values: list[float] = []
        counter = 0
        while len(values) < self._dim:
            digest = hashlib.sha256(f"{counter}:{text}".encode()).digest()
            values += [b / 127.5 - 1.0 for b in digest]
            counter += 1
        values = values[: self._dim]
        norm = math.sqrt(sum(v * v for v in values)) or 1.0
        return [v / norm for v in values]
