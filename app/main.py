"""FastAPI app factory. Run with:  uvicorn app.main:app"""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from pymongo.errors import PyMongoError

from app.api.v1 import health_router, resume_router
from app.core.config import get_settings
from app.core.errors import register_error_handlers
from app.core.logging import configure_logging
from app.core.middleware import register_request_middleware
from app.repositories.indexes import ensure_indexes
from app.repositories.mongo import create_client, get_database

API_V1_PREFIX = "/api/v1"

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Open one Mongo client for the process and make sure indexes exist."""
    settings = get_settings()
    client = create_client(settings)
    app.state.db = get_database(client, settings.mongodb_db)
    try:
        await ensure_indexes(app.state.db)
    except PyMongoError:
        # Start anyway (vs crash): on the free tier Atlas may be waking up, and a crash
        # loop helps nobody. /health/ready reports the DB as down until it answers;
        # indexes are created on the next start or with `python -m scripts.create_indexes`.
        logger.exception("indexes.ensure_failed")
    try:
        yield
    finally:
        await client.close()


def create_app() -> FastAPI:
    """Build the app. A factory (not a module-level singleton) so tests get a fresh app."""
    settings = get_settings()
    configure_logging(settings.log_level)

    app = FastAPI(title="Recruiter: Resume Search", version=settings.app_version, lifespan=lifespan)
    register_request_middleware(app)
    register_error_handlers(app)
    app.include_router(health_router.router, prefix=API_V1_PREFIX)
    app.include_router(resume_router.router, prefix=API_V1_PREFIX)

    logger.info(
        "app.started", extra={"env": settings.app_env.value, "version": settings.app_version}
    )
    return app


app = create_app()
