"""Insert deterministic synthetic resumes (see scripts/synthetic_resumes.py), each with
its own PDF (scripts/resume_pdf.py) in the file store, so preview and download work.

python -m scripts.seed_resumes --count 11000 --uri mongodb://localhost:27017/?directConnection=true

PDFs go to the store FILE_STORE / FILE_STORE_DIR name: the API reading them must use the
same settings.
"""

import argparse
import asyncio
import hashlib
import logging
import time
from concurrent.futures import Executor, ProcessPoolExecutor

from app.adapters.factory import build_file_store
from app.core.config import get_settings
from app.core.logging import configure_logging
from app.interfaces.file_store import FileStore
from app.models.resume import NewResume, ResumeFile
from app.repositories.indexes import ensure_indexes
from app.repositories.resume_repository import MongoResumeRepository
from app.services.ingest_service import PDF_CONTENT_TYPE, pdf_key
from scripts.db_target import add_target_args, open_db
from scripts.resume_pdf import render
from scripts.synthetic_resumes import generate

logger = logging.getLogger("scripts.seed_resumes")

BATCH = 1000  # well under Mongo's 16 MB / 100k-op batch limits; keeps memory flat


async def attach_pdfs(
    resumes: list[NewResume], files: FileStore, pool: Executor
) -> list[NewResume]:
    """Render each resume's PDF (in worker processes: ~50 ms of CPU each), store it by
    content hash like an upload, and point the resume at it."""
    out = []
    for resume, data in zip(resumes, pool.map(render, resumes, chunksize=50), strict=True):
        sha256 = hashlib.sha256(data).hexdigest()
        await files.put(pdf_key(sha256), data, PDF_CONTENT_TYPE)
        meta = ResumeFile(filename=f"{resume.external_id}.pdf", size_bytes=len(data), sha256=sha256)
        out.append(resume.model_copy(update={"file": meta}))
    return out


async def seed(args: argparse.Namespace) -> int:
    client, db = open_db(args)
    try:
        await ensure_indexes(db)
        repo = MongoResumeRepository(db)
        files = build_file_store(get_settings())
        resumes = generate(args.count, seed=args.seed)
        start = time.perf_counter()
        with ProcessPoolExecutor() as pool:
            for i in range(0, len(resumes), BATCH):
                batch = resumes[i : i + BATCH]
                if args.pdfs:
                    batch = await attach_pdfs(batch, files, pool)
                await repo.insert_many(batch)
        logger.info(
            "seed.done",
            extra={
                "count": len(resumes),
                "pdfs": args.pdfs,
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
    parser.add_argument(
        "--no-pdfs", dest="pdfs", action="store_false", help="skip the PDFs (faster)"
    )
    asyncio.run(seed(parser.parse_args()))
