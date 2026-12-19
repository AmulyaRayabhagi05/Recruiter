"""Ask the LLM where the most-seen unknown terms belong in the knowledge base.

python -m scripts.propose_kb --limit 100

Confident proposals (>= 0.85) are added automatically and marked `auto`; confident
"not a skill" answers are rejected; the rest wait at GET /api/v1/kb/candidates.
Runs on a schedule in GitHub Actions (.github/workflows/kb-propose.yml) once enabled.
"""

import argparse
import asyncio
import logging
from collections import Counter

from app.adapters.factory import build_skill_proposer
from app.core.config import get_settings
from app.core.logging import configure_logging
from app.repositories.indexes import ensure_indexes
from app.repositories.resume_repository import MongoResumeRepository
from app.repositories.skill_repository import MongoKbCandidateRepository, MongoSkillRepository
from app.services.kb_service import KbService
from scripts.db_target import add_target_args, open_db

logger = logging.getLogger("scripts.propose_kb")


async def run(args: argparse.Namespace) -> Counter[str]:
    client, db = open_db(args)
    try:
        await ensure_indexes(db)
        kb = KbService(
            MongoSkillRepository(db), MongoKbCandidateRepository(db), MongoResumeRepository(db)
        )
        return await kb.propose(build_skill_proposer(get_settings()), args.limit)
    finally:
        await client.close()


if __name__ == "__main__":
    configure_logging()
    parser = argparse.ArgumentParser(description=__doc__)
    add_target_args(parser)
    parser.add_argument("--limit", type=int, default=100, help="most-seen new terms to look at")
    asyncio.run(run(parser.parse_args()))
