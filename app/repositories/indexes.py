"""Every MongoDB index the app relies on: defined once, created idempotently.

Used by the app at startup, by `python -m scripts.create_indexes`, by the integration
tests and by the index benchmark, so there is only one definition to keep right.
Each index exists for a specific query; the comment names it.
"""

import logging

from pymongo import ASCENDING, DESCENDING, IndexModel
from pymongo.asynchronous.database import AsyncDatabase

from app.repositories.mongo import RESUMES, Document

logger = logging.getLogger(__name__)

RESUME_INDEXES = [
    # GET /resumes/by-external-id/{id}. Unique, but only for docs that have one:
    # a partial index (vs sparse) is the form Atlas recommends and it also keeps
    # explicit nulls out of the uniqueness check.
    IndexModel(
        [("external_id", ASCENDING)],
        name="ix_resume_external",
        unique=True,
        partialFilterExpression={"external_id": {"$type": "string"}},
    ),
    # GET /resumes (newest first, keyset pagination). _id is the tie-breaker so
    # resumes with the same updated_at still page in a stable order.
    IndexModel([("updated_at", DESCENDING), ("_id", DESCENDING)], name="ix_resume_updated"),
]


async def ensure_indexes(db: AsyncDatabase[Document]) -> list[str]:
    """Create any missing indexes. Safe to run repeatedly (no-op when they exist)."""
    names = await db[RESUMES].create_indexes(RESUME_INDEXES)
    logger.info("indexes.ensured", extra={"collection": RESUMES, "indexes": names})
    return names
