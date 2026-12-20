"""Give every stored resume a vector from the current embedding model and text recipe.

Ingest embeds each new resume, so this is for the rest: resumes stored before vectors
existed, loaded with the offline fake embedder, or embedded by a model since replaced.
Vectors from two models can't be compared, so semantic search needs all of them made by
the one the app queries with.
"""

import asyncio
import logging
import time

from app.interfaces.embedder import Embedder
from app.interfaces.resume_repository import ResumeRepository
from app.services.resume_text import embedding_text, vector_tag

logger = logging.getLogger(__name__)


async def embed_stale(
    resumes: ResumeRepository, embedder: Embedder, batch: int, parallel: int = 1
) -> int:
    """Embed resumes whose vector is missing or from another model; returns how many.

    `parallel` batches are embedded at once: the model runs outside the GIL, so threads
    use more cores (it is CPU-bound, ~0.2-0.5 s per resume on one core)."""
    started, done, after = time.perf_counter(), 0, None
    tag = vector_tag(embedder.name)
    while rows := await resumes.stale_embeddings(tag, after, batch * parallel):
        groups = [rows[i : i + batch] for i in range(0, len(rows), batch)]
        vectors = await asyncio.gather(
            *(embedder.embed([embedding_text(r) for r in g]) for g in groups)
        )
        flat = [v for group in vectors for v in group]
        await resumes.set_embeddings({r.id: v for r, v in zip(rows, flat, strict=True)}, tag)
        done, after = done + len(rows), rows[-1].id
        logger.info(
            "embed.progress",
            extra={"resumes": done, "latency_ms": round((time.perf_counter() - started) * 1000)},
        )
    return done
