"""Give stored resumes vectors from the configured embedding model (EMBEDDER in .env).

    python -m scripts.embed_resumes --uri "mongodb://localhost:27018/?directConnection=true"
    python -m scripts.embed_resumes --embedder fastembed --parallel 4

Only resumes without a vector from this model are embedded, so it can be stopped and
re-run. Run it after switching models, or after loading resumes with the offline fake.
"""

import argparse
import asyncio
import logging

from app.adapters.factory import build_embedder
from app.core.config import EmbedderKind, get_settings
from app.core.logging import configure_logging
from app.repositories.resume_repository import MongoResumeRepository
from app.services.embedding_service import embed_stale
from scripts.db_target import add_target_args, open_db

logger = logging.getLogger("scripts.embed_resumes")


async def run(args: argparse.Namespace) -> int:
    settings = get_settings()
    if args.embedder:
        settings = settings.model_copy(update={"embedder": EmbedderKind(args.embedder)})
    embedder = build_embedder(settings)
    client, db = open_db(args)
    try:
        done = await embed_stale(MongoResumeRepository(db), embedder, args.batch, args.parallel)
        logger.info("embed.done", extra={"resumes": done, "model": embedder.name})
        return done
    finally:
        await client.close()


if __name__ == "__main__":
    configure_logging()
    parser = argparse.ArgumentParser(description=__doc__)
    add_target_args(parser)
    parser.add_argument("--embedder", choices=[k.value for k in EmbedderKind])
    parser.add_argument("--batch", type=int, default=32, help="resumes per model call")
    parser.add_argument("--parallel", type=int, default=1, help="model calls at once")
    asyncio.run(run(parser.parse_args()))
