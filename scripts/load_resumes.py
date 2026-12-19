"""Load the preloaded resume set: every PDF in a folder, through the same pipeline as uploads.

python -m scripts.load_resumes --dir path/to/resumes
python -m scripts.load_resumes --dir path/to/resumes --queue-only   # let the running app process

Each file name (without .pdf) becomes the resume's unique id (external_id), e.g.
10554236.pdf -> 10554236. Reloading the folder is safe: files already loaded (same id or
same bytes) are skipped. Subfolders are included.

Reuses IngestService (checks, dedupe, storage, queue) and IngestWorker (extraction,
embedding) rather than a separate fast path, so a loaded resume and an uploaded one are
built exactly the same way. The extractor and embedder come from .env as in the app;
skills are mapped through the knowledge base (run `python -m scripts.import_kb` first).
"""

import argparse
import asyncio
import logging
import time
from collections import Counter
from pathlib import Path

from app.adapters.factory import build_embedder, build_extractor, build_file_store
from app.core.config import get_settings
from app.core.errors import ConflictError, PayloadTooLargeError, UnsupportedFileError
from app.core.limits import MAX_EXTERNAL_ID_LEN, WORKER_IDLE_POLL_SECONDS
from app.core.logging import configure_logging
from app.interfaces.ingest_job_repository import IngestJobRepository
from app.repositories.indexes import ensure_indexes
from app.repositories.ingest_job_repository import MongoIngestJobRepository
from app.repositories.resume_repository import MongoResumeRepository
from app.repositories.skill_repository import MongoKbCandidateRepository, MongoSkillRepository
from app.services.ingest_service import IngestService, Upload
from app.services.kb_service import KbService
from app.workers.ingest_worker import IngestWorker
from scripts.db_target import add_target_args, open_db

logger = logging.getLogger("scripts.load_resumes")


def find_pdfs(folder: Path) -> list[Path]:
    """Every .pdf (any case) under `folder`, in a stable order."""
    return sorted(p for p in folder.rglob("*") if p.is_file() and p.suffix.lower() == ".pdf")


async def queue_folder(service: IngestService, files: list[Path]) -> tuple[Counter[str], list[str]]:
    """Queue each file. Returns counts (queued, already_loaded, rejected) and new job ids."""
    counts: Counter[str] = Counter()
    job_ids: list[str] = []
    for path in files:
        resume_id = path.stem
        if len(resume_id) > MAX_EXTERNAL_ID_LEN:
            logger.warning("load.rejected", extra={"id": resume_id[:40], "code": "id_too_long"})
            counts["rejected"] += 1
            continue
        try:
            accepted = await service.accept(Upload(path.name, path.read_bytes()), resume_id)
        except ConflictError:
            counts["already_loaded"] += 1
        except (UnsupportedFileError, PayloadTooLargeError) as exc:
            # File names are the resume ids here, so logging them identifies the file
            # without exposing anything from inside the resume.
            logger.warning("load.rejected", extra={"id": resume_id, "code": exc.code})
            counts["rejected"] += 1
        else:
            counts["already_loaded" if accepted.duplicate else "queued"] += 1
            if not accepted.duplicate:
                job_ids.append(accepted.job.id)
    return counts, job_ids


async def drain(worker: IngestWorker, jobs: IngestJobRepository, poll: float) -> None:
    """Process jobs until none are open. Jobs waiting out a retry delay are waited for."""
    while await jobs.count_open():
        if not await worker.run_once():
            await asyncio.sleep(poll)


async def outcomes(jobs: IngestJobRepository, job_ids: list[str]) -> Counter[str]:
    """How this run's jobs ended: "done", or "failed:<error_code>", or still open."""
    result: Counter[str] = Counter()
    for job_id in job_ids:
        job = await jobs.get(job_id)
        if job is not None:
            failed = job.status == "failed"
            result[f"failed:{job.error_code}" if failed else job.status.value] += 1
    return result


async def load(args: argparse.Namespace) -> Counter[str]:
    folder = Path(args.dir)
    if not folder.is_dir():
        raise SystemExit(f"Not a folder: {folder}")
    settings = get_settings()
    client, db = open_db(args)
    try:
        await ensure_indexes(db)
        jobs, resumes = MongoIngestJobRepository(db), MongoResumeRepository(db)
        files = build_file_store(settings)
        start = time.perf_counter()
        counts, job_ids = await queue_folder(IngestService(jobs, resumes, files), find_pdfs(folder))
        logger.info("load.queued", extra=dict(counts))
        if not args.queue_only:
            logger.info("load.processing", extra={"extractor": settings.extractor.value})
            kb = KbService(MongoSkillRepository(db), MongoKbCandidateRepository(db), resumes)
            extractor, embedder = build_extractor(settings), build_embedder(settings)
            worker = IngestWorker(jobs, resumes, files, extractor, embedder, kb)
            await drain(worker, jobs, WORKER_IDLE_POLL_SECONDS)
            counts.update(await outcomes(jobs, job_ids))
        seconds = round(time.perf_counter() - start)
        logger.info("load.done", extra={**counts, "seconds": seconds})
        return counts
    finally:
        await client.close()


if __name__ == "__main__":
    configure_logging()
    parser = argparse.ArgumentParser(description=__doc__)
    add_target_args(parser)
    parser.add_argument("--dir", required=True, help="folder of resume PDFs (subfolders included)")
    parser.add_argument(
        "--queue-only", action="store_true", help="only queue; the running app's worker processes"
    )
    asyncio.run(load(parser.parse_args()))
