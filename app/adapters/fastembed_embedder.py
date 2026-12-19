"""Real embeddings with fastembed (ONNX runtime, no PyTorch), in-process.

In-process (vs a hosted embedding API): no network hop (saves ~80-300 ms per query),
free, and resume text never leaves the container. The model (~130 MB) downloads on
first use and is cached; it loads lazily so app startup stays fast.
"""

import asyncio
import threading
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from fastembed import TextEmbedding


class FastEmbedEmbedder:
    def __init__(self, model_name: str, dim: int) -> None:
        self._model_name = model_name
        self._dim = dim
        self._model: TextEmbedding | None = None
        self._lock = threading.Lock()

    @property
    def dim(self) -> int:
        return self._dim

    def _load(self) -> "TextEmbedding":
        with self._lock:  # two first calls at once must not load the model twice
            if self._model is None:
                from fastembed import TextEmbedding  # heavy import, only when used

                self._model = TextEmbedding(model_name=self._model_name)
            return self._model

    def _embed_sync(self, texts: list[str]) -> list[list[float]]:
        vectors = [v.tolist() for v in self._load().embed(texts)]
        if vectors and len(vectors[0]) != self._dim:
            raise ValueError(
                f"{self._model_name} gives {len(vectors[0])} dims, expected {self._dim}"
            )
        return vectors

    async def embed(self, texts: list[str]) -> list[list[float]]:
        # CPU-bound: run in a thread so requests keep being served meanwhile.
        return await asyncio.to_thread(self._embed_sync, texts)
