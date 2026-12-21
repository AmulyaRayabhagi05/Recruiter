"""FastAPI app factory. Run with:  uvicorn app.main:app"""

import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from pymongo.errors import PyMongoError

from app.adapters.factory import (
    build_embedder,
    build_extractor,
    build_file_store,
    build_jd_reader,
)
from app.api.v1 import (
    health_router,
    ingest_router,
    kb_router,
    posting_router,
    resume_router,
    search_router,
)
from app.api.web_router import build_web_router
from app.core.config import Settings, get_settings
from app.core.errors import register_error_handlers
from app.core.logging import configure_logging
from app.core.middleware import register_request_middleware
from app.interfaces.embedder import Embedder
from app.repositories.indexes import ensure_indexes, ensure_search_indexes
from app.repositories.ingest_job_repository import MongoIngestJobRepository
from app.repositories.mongo import create_client, get_database
from app.repositories.resume_repository import MongoResumeRepository
from app.repositories.skill_repository import MongoKbCandidateRepository, MongoSkillRepository
from app.services.kb_service import KbService
from app.services.suggest_service import Vocabulary
from app.workers.ingest_worker import IngestWorker

API_V1_PREFIX = "/api/v1"

logger = logging.getLogger(__name__)


def _start_worker(app: FastAPI, settings: Settings, stop: asyncio.Event) -> asyncio.Task[None]:
    db = app.state.db
    resumes = MongoResumeRepository(db)
    worker = IngestWorker(
        jobs=MongoIngestJobRepository(db),
        resumes=resumes,
        files=app.state.file_store,
        extractor=build_extractor(settings),
        embedder=app.state.embedder,
        kb=KbService(MongoSkillRepository(db), MongoKbCandidateRepository(db), resumes),
    )
    return asyncio.create_task(worker.run_forever(stop), name="ingest-worker")


async def warm_embedder(embedder: Embedder) -> None:
    """Load the embedding model at startup, not on the first recruiter's search (measured
    ~3.7 s with bge-small). Free hosts sleep when idle, so every wake-up would charge it."""
    try:
        await embedder.embed_query("warm up")
    except Exception:
        # Start anyway, as with indexes: the first search then retries the load and
        # reports its error to that request, instead of the whole app crash-looping.
        logger.exception("embedder.warm_failed")


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Open one Mongo client, make sure indexes exist, and run the ingest worker."""
    settings = get_settings()
    client = create_client(settings)
    app.state.db = get_database(client, settings.mongodb_db)
    app.state.file_store = build_file_store(settings)
    # One embedder for the app: the model loads once (~130 MB), and search and the ingest
    # worker share it and its cache of recent query vectors.
    app.state.embedder = build_embedder(settings)
    # One LLM client for reading job descriptions (None offline: the rules read them).
    app.state.jd_reader = build_jd_reader(settings)
    try:
        await ensure_indexes(app.state.db)
        await ensure_search_indexes(app.state.db, settings.embedding_dim)
    except PyMongoError:
        # Start anyway (vs crash): on the free tier Atlas may be waking up, and a crash
        # loop helps nobody. /health/ready reports the DB as down until it answers;
        # indexes are created on the next start or with `python -m scripts.create_indexes`.
        logger.exception("indexes.ensure_failed")
    # In the background (vs before serving): on a free host's slice of a CPU the load took
    # ~90 s, and the host saw no open port meanwhile. A search arriving first waits for the
    # same load (the embedder's lock), so nothing is computed twice.
    warm = asyncio.create_task(warm_embedder(app.state.embedder), name="embedder-warm-up")
    stop = asyncio.Event()
    worker = _start_worker(app, settings, stop) if settings.worker_enabled else None
    try:
        yield
    finally:
        stop.set()
        warm.cancel()
        if worker:
            await worker  # finishes the job in hand (if any), then returns
        await client.close()


def create_app() -> FastAPI:
    """Build the app. A factory (not a module-level singleton) so tests get a fresh app."""
    settings = get_settings()
    configure_logging(settings.log_level)

    app = FastAPI(title="Recruiter: Resume Search", version=settings.app_version, lifespan=lifespan)
    # One cache of search-box terms per app (vs per request), so typing reuses it.
    app.state.vocabulary = Vocabulary()
    register_request_middleware(app)
    register_error_handlers(app)
    app.include_router(health_router.router, prefix=API_V1_PREFIX)
    app.include_router(resume_router.router, prefix=API_V1_PREFIX)
    app.include_router(ingest_router.router, prefix=API_V1_PREFIX)
    app.include_router(kb_router.router, prefix=API_V1_PREFIX)
    app.include_router(search_router.router, prefix=API_V1_PREFIX)
    app.include_router(search_router.similar_router, prefix=API_V1_PREFIX)
    app.include_router(posting_router.router, prefix=API_V1_PREFIX)
    web = Path(settings.web_dir)
    if (web / "index.html").is_file():
        app.include_router(build_web_router(web))  # last: it catches every other path
    else:
        logger.info("web.not_built", extra={"web_dir": settings.web_dir})

    logger.info(
        "app.started", extra={"env": settings.app_env.value, "version": settings.app_version}
    )
    return app


app = create_app()
