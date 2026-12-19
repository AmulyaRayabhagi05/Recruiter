"""MongoDB implementation of ResumeRepository (the only code that queries `resumes`)."""

import logging
from collections.abc import Callable
from datetime import UTC, datetime

from bson import ObjectId
from pymongo import DESCENDING
from pymongo.asynchronous.database import AsyncDatabase

from app.interfaces.resume_repository import PageKey
from app.models.resume import CURRENT_SCHEMA_VERSION, NewResume, Resume
from app.repositories.mongo import RESUMES, Document

logger = logging.getLogger(__name__)

# from_version -> function returning the document at from_version + 1.
# Empty while v1 is the only version; add an entry with every schema change.
UPGRADES: dict[int, Callable[[Document], Document]] = {}


def upgrade_document(doc: Document) -> Document:
    """Bring a stored document up to CURRENT_SCHEMA_VERSION, one step at a time.

    Upgrade on read (vs a one-off migration): old and new documents can coexist, so a
    deploy never has to wait for a migration. A document *newer* than this code (seen
    during a rollback) is left as is: changes are additive, so the model still reads it.
    """
    version = doc.get("schema_version", 1)
    while version < CURRENT_SCHEMA_VERSION:
        doc = UPGRADES[version](doc)
        version += 1
        doc["schema_version"] = version
    return doc


def to_resume(doc: Document) -> Resume:
    doc = upgrade_document(dict(doc))
    doc["id"] = str(doc.pop("_id"))
    return Resume.model_validate(doc)


class MongoResumeRepository:
    def __init__(self, db: AsyncDatabase[Document]) -> None:
        self._col = db[RESUMES]

    async def get_by_id(self, resume_id: str) -> Resume | None:
        doc = await self._col.find_one(id_filter(resume_id))
        return to_resume(doc) if doc else None

    async def get_by_external_id(self, external_id: str) -> Resume | None:
        doc = await self._col.find_one(external_id_filter(external_id))
        return to_resume(doc) if doc else None

    async def list_page(self, limit: int, after: PageKey | None) -> list[Resume]:
        # Keyset pagination (vs skip/offset): each page is one index seek on
        # ix_resume_updated, so page 500 costs the same as page 1. skip(n) would walk
        # n index entries first. Trade-off: no "jump to page N", only next.
        query = page_after_filter(after) if after else {}
        cursor = self._col.find(query).sort(PAGE_SORT).limit(limit)
        return [to_resume(doc) async for doc in cursor]

    async def insert_many(self, resumes: list[NewResume]) -> list[str]:
        now = datetime.now(UTC)
        docs = [
            {
                **r.model_dump(),
                "schema_version": CURRENT_SCHEMA_VERSION,
                "created_at": now,
                "updated_at": now,
            }
            for r in resumes
        ]
        result = await self._col.insert_many(docs)
        logger.info("resumes.inserted", extra={"count": len(result.inserted_ids)})
        return [str(i) for i in result.inserted_ids]


# Query builders are module-level so the index tests explain the *exact* queries used.

PAGE_SORT = [("updated_at", DESCENDING), ("_id", DESCENDING)]


def id_filter(resume_id: str) -> Document:
    return {"_id": ObjectId(resume_id)}


def external_id_filter(external_id: str) -> Document:
    # The `$type` clause is what lets Mongo use the *partial* index ix_resume_external:
    # the planner only picks a partial index when the query implies its filter, and
    # plain equality doesn't. Without it every lookup is a COLLSCAN (caught by the tests).
    return {"external_id": {"$eq": external_id, "$type": "string"}}


def page_after_filter(after: PageKey) -> Document:
    """Everything strictly after (updated_at, id) in (updated_at desc, _id desc) order."""
    updated_at, last_id = after
    oid = ObjectId(last_id)
    return {
        "$or": [
            {"updated_at": {"$lt": updated_at}},
            {"updated_at": updated_at, "_id": {"$lt": oid}},
        ]
    }
