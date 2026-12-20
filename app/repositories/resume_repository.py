"""MongoDB implementation of ResumeRepository (the only code that queries `resumes`)."""

import logging
from collections.abc import Callable
from datetime import UTC, datetime

from bson import ObjectId
from pymongo import ASCENDING, DESCENDING, UpdateOne
from pymongo.asynchronous.database import AsyncDatabase
from pymongo.errors import BulkWriteError

from app.core.errors import ConflictError
from app.interfaces.resume_repository import PageKey
from app.models.resume import (
    CURRENT_SCHEMA_VERSION,
    Job,
    NewResume,
    Project,
    Resume,
    ResumeSections,
    ResumeTags,
    evidence_text,
)
from app.repositories.mongo import RESUMES, Document

logger = logging.getLogger(__name__)

DUPLICATE_KEY = 11000


def _v1_to_v2(doc: Document) -> Document:
    """v2 added contact, certifications, projects, languages, sections and file."""
    return {
        "contact": None,
        "certifications": [],
        "projects": [],
        "languages": [],
        "sections": None,
        "file": None,
        **doc,
    }


# from_version -> function returning the document at from_version + 1.
# Add an entry with every schema change; never edit or remove an old one.
UPGRADES: dict[int, Callable[[Document], Document]] = {1: _v1_to_v2}

# The vector is ~3 KB per resume and only the database needs it (vector search),
# so it is read back only by `get_embedding` (similar resumes).
WITHOUT_EMBEDDING: Document = {"embedding": 0, "embedded_with": 0}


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
        doc = await self._col.find_one(id_filter(resume_id), WITHOUT_EMBEDDING)
        return to_resume(doc) if doc else None

    async def get_by_external_id(self, external_id: str) -> Resume | None:
        doc = await self._col.find_one(external_id_filter(external_id), WITHOUT_EMBEDDING)
        return to_resume(doc) if doc else None

    async def list_page(self, limit: int, after: PageKey | None) -> list[Resume]:
        # Keyset pagination (vs skip/offset): each page is one index seek on
        # ix_resume_updated, so page 500 costs the same as page 1. skip(n) would walk
        # n index entries first. Trade-off: no "jump to page N", only next.
        query = page_after_filter(after) if after else {}
        cursor = self._col.find(query, WITHOUT_EMBEDDING).sort(PAGE_SORT).limit(limit)
        return [to_resume(doc) async for doc in cursor]

    async def insert_many(
        self,
        resumes: list[NewResume],
        embeddings: list[list[float]] | None = None,
        embedded_with: str | None = None,
    ) -> list[str]:
        if embeddings is not None and len(embeddings) != len(resumes):
            raise ValueError("one embedding per resume")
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
        for doc, vector in zip(docs, embeddings or [], strict=False):
            doc["embedding"] = vector
            doc["embedded_with"] = embedded_with
        try:
            result = await self._col.insert_many(docs)
        except BulkWriteError as exc:
            # The only unique key we write is external_id (ix_resume_external).
            codes = {e.get("code") for e in exc.details.get("writeErrors", [])}
            if codes == {DUPLICATE_KEY}:
                raise ConflictError("A resume with that external id already exists") from exc
            raise
        logger.info("resumes.inserted", extra={"count": len(result.inserted_ids)})
        return [str(i) for i in result.inserted_ids]

    async def list_tags(
        self, skill_ids: list[str] | None = None, unmapped: list[str] | None = None
    ) -> list[ResumeTags]:
        if skill_ids == [] and unmapped == []:
            return []
        cursor = self._col.find(tags_filter(skill_ids, unmapped), TAG_FIELDS | EVIDENCE_FIELDS)
        return [to_tags(doc) async for doc in cursor]

    async def set_tags(self, tags: list[ResumeTags]) -> None:
        if not tags:
            return
        updates = [UpdateOne(id_filter(t.id), {"$set": t.model_dump(exclude={"id"})}) for t in tags]
        await self._col.bulk_write(updates, ordered=False)
        logger.info("resumes.retagged", extra={"count": len(tags)})

    async def stale_embeddings(self, model: str, after: str | None, limit: int) -> list[Resume]:
        cursor = (
            self._col.find(stale_filter(model, after), WITHOUT_EMBEDDING)
            .sort("_id", ASCENDING)
            .limit(limit)
        )
        return [to_resume(doc) async for doc in cursor]

    async def set_embeddings(self, vectors: dict[str, list[float]], model: str) -> None:
        if not vectors:
            return
        updates = [
            UpdateOne(id_filter(rid), {"$set": {"embedding": v, "embedded_with": model}})
            for rid, v in vectors.items()
        ]
        await self._col.bulk_write(updates, ordered=False)
        logger.info("resumes.embedded", extra={"count": len(vectors), "model": model})

    async def get_embedding(self, resume_id: str) -> list[float] | None:
        doc = await self._col.find_one(id_filter(resume_id), {"embedding": 1})
        vector: list[float] | None = doc.get("embedding") if doc else None
        return vector


TAG_FIELDS = {
    "skills": 1,
    "skill_ancestors": 1,
    "skill_categories": 1,
    "unmapped_skills": 1,
    "evidenced_skills": 1,
    "evidenced_ancestors": 1,
    "category_strength": 1,
    "titles": 1,
}
# Only what evidence and title levels are computed from (not the whole resume).
EVIDENCE_FIELDS = {"jobs": 1, "sections.experience": 1, "sections.projects": 1, "projects": 1}


def to_tags(doc: Document) -> ResumeTags:
    sections = doc.pop("sections", None)
    jobs = [Job.model_validate(j) for j in doc.pop("jobs", [])]
    text = evidence_text(
        (j.title for j in jobs),
        ResumeSections.model_validate(sections) if sections else None,
        (Project.model_validate(p) for p in doc.pop("projects", [])),
    )
    return ResumeTags(id=str(doc.pop("_id")), **doc, evidence=text, jobs=jobs)


def tags_filter(skill_ids: list[str] | None, unmapped: list[str] | None) -> Document:
    clauses: list[Document] = []
    if skill_ids:
        clauses.append({"skills": {"$in": skill_ids}})
    if unmapped:
        clauses.append({"unmapped_skills": {"$in": unmapped}})
    return {"$or": clauses} if clauses else {}


# Query builders are module-level so the index tests explain the *exact* queries used.

PAGE_SORT = [("updated_at", DESCENDING), ("_id", DESCENDING)]


def id_filter(resume_id: str) -> Document:
    return {"_id": ObjectId(resume_id)}


def stale_filter(model: str, after: str | None) -> Document:
    """Resumes whose vector is missing or from another model, in _id order. Walking the
    _id index (vs an index on embedded_with) costs a scan of the stale check per resume,
    but only in the backfill script, and saves an index the app never needs."""
    query: Document = {"embedded_with": {"$ne": model}}
    if after:
        query["_id"] = {"$gt": ObjectId(after)}
    return query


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
