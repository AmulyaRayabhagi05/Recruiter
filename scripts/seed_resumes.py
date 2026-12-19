"""Insert deterministic synthetic resumes (see scripts/synthetic_resumes.py).

python -m scripts.seed_resumes --count 11000 --uri mongodb://localhost:27017/?directConnection=true
"""

import argparse
import asyncio
import logging
import time

from app.core.logging import configure_logging
from app.repositories.indexes import ensure_indexes
from app.repositories.resume_repository import MongoResumeRepository
from scripts.db_target import add_target_args, open_db
from scripts.synthetic_resumes import generate

logger = logging.getLogger("scripts.seed_resumes")

BATCH = 1000  # well under Mongo's 16 MB / 100k-op batch limits; keeps memory flat


async def seed(args: argparse.Namespace) -> int:
    client, db = open_db(args)
    try:
        await ensure_indexes(db)
        repo = MongoResumeRepository(db)
        resumes = generate(args.count, seed=args.seed)
        start = time.perf_counter()
        for i in range(0, len(resumes), BATCH):
            await repo.insert_many(resumes[i : i + BATCH])
        logger.info(
            "seed.done",
            extra={
                "count": len(resumes),
                "latency_ms": round((time.perf_counter() - start) * 1000),
            },
        )
        return len(resumes)
    finally:
        await client.close()


if __name__ == "__main__":
    configure_logging()
    parser = argparse.ArgumentParser(description=__doc__)
    add_target_args(parser)
    parser.add_argument("--count", type=int, default=11_000)
    parser.add_argument("--seed", type=int, default=42)
    asyncio.run(seed(parser.parse_args()))
