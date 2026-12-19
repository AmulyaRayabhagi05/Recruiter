"""Build the knowledge base (curated core + O*NET) and write it to MongoDB.

python -m scripts.import_kb                    # core + O*NET (downloaded from onetcenter.org)
python -m scripts.import_kb --onet-dir DIR     # O*NET from local copies of the two CSV files
python -m scripts.import_kb --core-only        # offline: just app/kb/tech_core.toml
python -m scripts.import_kb --retag            # then re-tag every stored resume

Safe to rerun: skills are replaced in place, ones that disappeared are deprecated (never
deleted), and skills learned from resumes are kept. O*NET data is CC BY 4.0
(USDOL/ETA); see the README for the attribution.
"""

import argparse
import asyncio
import logging
from pathlib import Path

import httpx

from app.core.logging import configure_logging
from app.repositories.indexes import ensure_indexes
from app.repositories.resume_repository import MongoResumeRepository
from app.repositories.skill_repository import MongoKbCandidateRepository, MongoSkillRepository
from app.services.kb_core import load_core
from app.services.kb_import import KbBuild, OnetTool, build_kb, parse_onet
from app.services.kb_service import KbService
from scripts.db_target import add_target_args, open_db

logger = logging.getLogger("scripts.import_kb")

ONET_VERSION = "31_1"
ONET_URL = "https://www.onetcenter.org/dl_files/database/db_{version}_csv/{file}"
ONET_FILES = ("software_skills.csv", "content_model_reference.csv")
MAX_CONFLICTS_LOGGED = 20


def read_onet(onet_dir: str | None, version: str) -> tuple[dict[str, str], list[OnetTool]]:
    """The two O*NET files, from a folder or downloaded (about 4 MB)."""
    texts = []
    for name in ONET_FILES:
        if onet_dir:
            texts.append((Path(onet_dir) / name).read_text(encoding="utf-8"))
        else:
            res = httpx.get(ONET_URL.format(version=version, file=name), timeout=60)
            res.raise_for_status()
            texts.append(res.text)
    return parse_onet(*texts)


def report(build: KbBuild) -> None:
    for conflict in build.conflicts[:MAX_CONFLICTS_LOGGED]:
        logger.warning("kb.conflict", extra={"detail": conflict})
    logger.info("kb.built", extra={"skills": len(build.skills), "conflicts": len(build.conflicts)})


async def run(args: argparse.Namespace) -> KbBuild:
    groups, tools = ({}, []) if args.core_only else read_onet(args.onet_dir, args.onet_version)
    client, db = open_db(args)
    try:
        await ensure_indexes(db)
        skills = MongoSkillRepository(db)
        build = build_kb(load_core(), groups, tools, await skills.list_learned())
        report(build)
        await skills.replace_all(build.skills)
        synonyms = await skills.save_synonyms(build.skills, replace=True)
        logger.info("kb.synonyms_written", extra={"count": synonyms})
        if args.retag:
            kb = KbService(skills, MongoKbCandidateRepository(db), MongoResumeRepository(db))
            logger.info("kb.retag_done", extra={"resumes": await kb.retag()})
        return build
    finally:
        await client.close()


if __name__ == "__main__":
    configure_logging()
    parser = argparse.ArgumentParser(description=__doc__)
    add_target_args(parser)
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--core-only", action="store_true", help="skip O*NET (offline)")
    source.add_argument("--onet-dir", help="folder with the O*NET CSV files")
    parser.add_argument("--onet-version", default=ONET_VERSION, help="e.g. 31_1")
    parser.add_argument("--retag", action="store_true", help="re-tag all resumes afterwards")
    asyncio.run(run(parser.parse_args()))
