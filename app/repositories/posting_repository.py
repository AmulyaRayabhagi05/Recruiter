"""MongoDB implementation of job postings (`job_postings` collection).

The shortlist is an array inside its posting (vs its own collection): a job's shortlist
is read and changed with the job, it is capped (MAX_SHORTLIST), and a document stays far
below Mongo's 16 MB limit at that cap. Adding to it is atomic, so two recruiters adding
at once can't push it past the cap or add one person twice.
"""

from datetime import UTC, datetime

from bson import ObjectId
from pymongo import DESCENDING
from pymongo.asynchronous.database import AsyncDatabase

from app.interfaces.resume_repository import PageKey
from app.models.posting import NewPosting, Posting, PostingSummary, ShortlistEntry
from app.repositories.mongo import JOB_POSTINGS, Document
from app.repositories.resume_repository import page_after_filter

SCHEMA_VERSION = 1
PAGE_SORT = [("updated_at", DESCENDING), ("_id", DESCENDING)]
SUMMARY_FIELDS = {"title": 1, "updated_at": 1, "shortlist.resume_id": 1}


def _now() -> datetime:
    now = datetime.now(UTC)  # Mongo keeps milliseconds: truncate so reads equal writes
    return now.replace(microsecond=now.microsecond // 1000 * 1000)


def to_posting(doc: Document) -> Posting:
    doc = dict(doc)
    doc["id"] = str(doc.pop("_id"))
    doc.pop("schema_version", None)
    return Posting.model_validate(doc)


def to_summary(doc: Document) -> PostingSummary:
    return PostingSummary(
        id=str(doc["_id"]),
        title=doc["title"],
        shortlisted=len(doc.get("shortlist", [])),
        updated_at=doc["updated_at"],
    )


def id_filter(posting_id: str) -> Document:
    return {"_id": ObjectId(posting_id)}


def note_filter(posting_id: str, resume_id: str) -> Document:
    return {**id_filter(posting_id), "shortlist.resume_id": resume_id}


def room_filter(posting_id: str, resume_id: str, cap: int) -> Document:
    """The posting, if it doesn't list this person yet and has fewer than `cap`."""
    return {
        **id_filter(posting_id),
        "shortlist.resume_id": {"$ne": resume_id},
        f"shortlist.{cap - 1}": {"$exists": False},
    }


class MongoPostingRepository:
    def __init__(self, db: AsyncDatabase[Document]) -> None:
        self._col = db[JOB_POSTINGS]

    async def create(self, posting: NewPosting) -> Posting:
        now = _now()
        doc: Document = {
            **posting.model_dump(),
            "shortlist": [],
            "schema_version": SCHEMA_VERSION,
            "created_at": now,
            "updated_at": now,
        }
        result = await self._col.insert_one(doc)
        doc["_id"] = result.inserted_id
        return to_posting(doc)

    async def get(self, posting_id: str) -> Posting | None:
        doc = await self._col.find_one(id_filter(posting_id))
        return to_posting(doc) if doc else None

    async def list_page(self, limit: int, after: PageKey | None) -> list[PostingSummary]:
        query = page_after_filter(after) if after else {}
        cursor = self._col.find(query, SUMMARY_FIELDS).sort(PAGE_SORT).limit(limit)
        return [to_summary(doc) async for doc in cursor]

    async def update(self, posting_id: str, fields: dict[str, object]) -> Posting | None:
        doc = await self._col.find_one_and_update(
            id_filter(posting_id),
            {"$set": {**fields, "updated_at": _now()}},
            return_document=True,
        )
        return to_posting(doc) if doc else None

    async def delete(self, posting_id: str) -> bool:
        return (await self._col.delete_one(id_filter(posting_id))).deleted_count == 1

    async def put_shortlisted(self, posting_id: str, entry: ShortlistEntry, cap: int) -> bool:
        now = _now()
        noted = await self._col.update_one(
            note_filter(posting_id, entry.resume_id),
            {"$set": {"shortlist.$.note": entry.note, "updated_at": now}},
        )
        if noted.matched_count:
            return True
        added = await self._col.update_one(
            room_filter(posting_id, entry.resume_id, cap),
            {"$push": {"shortlist": entry.model_dump()}, "$set": {"updated_at": now}},
        )
        return added.matched_count == 1

    async def remove_shortlisted(self, posting_id: str, resume_id: str) -> bool:
        result = await self._col.update_one(
            id_filter(posting_id),
            {"$pull": {"shortlist": {"resume_id": resume_id}}, "$set": {"updated_at": _now()}},
        )
        return result.matched_count == 1
