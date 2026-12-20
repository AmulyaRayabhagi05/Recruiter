"""Real embeddings with fastembed (ONNX runtime, no PyTorch), in-process.

In-process (vs a hosted embedding API): no network hop (saves ~80-300 ms per query),
free, and resume text never leaves the container. The model (~130 MB) downloads on
first use and is cached; it loads lazily so app startup stays fast.
"""

import asyncio
import threading
from collections import OrderedDict
from typing import TYPE_CHECKING

from app.core.limits import QUERY_VECTOR_CACHE

if TYPE_CHECKING:
    from fastembed import TextEmbedding

# BGE models are trained to find passages for a short query written with this instruction
# in front (the resume side goes in as is). fastembed doesn't add it for them.
BGE_QUERY_PREFIX = "Represent this sentence for searching relevant passages: "


def query_prefix(model_name: str) -> str:
    return BGE_QUERY_PREFIX if "bge-" in model_name.lower() else ""


class FastEmbedEmbedder:
    def __init__(self, model_name: str, dim: int, threads: int | None = None) -> None:
        self._model_name = model_name
        self._threads = threads  # None: the ONNX runtime's default (every core)
        self._dim = dim
        self._model: TextEmbedding | None = None
        self._lock = threading.Lock()
        # Recent query vectors: paging through results asks for the same query again,
        # and a query costs ~50 ms of CPU. In-process LRU (vs Redis): free, and a
        # cold cache only costs that one embedding.
        self._queries: OrderedDict[str, list[float]] = OrderedDict()

    @property
    def dim(self) -> int:
        return self._dim

    @property
    def name(self) -> str:
        return self._model_name

    def _load(self) -> "TextEmbedding":
        with self._lock:  # two first calls at once must not load the model twice
            if self._model is None:
                from fastembed import TextEmbedding  # heavy import, only when used

                self._model = TextEmbedding(model_name=self._model_name, threads=self._threads)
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

    async def embed_query(self, text: str) -> list[float]:
        if (cached := self._queries.get(text)) is not None:
            self._queries.move_to_end(text)
            return cached
        [vector] = await self.embed([query_prefix(self._model_name) + text])
        self._queries[text] = vector
        if len(self._queries) > QUERY_VECTOR_CACHE:
            self._queries.popitem(last=False)
        return vector
