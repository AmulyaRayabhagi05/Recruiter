"""MongoDB implementation of the upload queue (`ingest_jobs` collection).

A queue in Mongo (vs Redis): one less service to run for free, and a job's state is
queryable by id for the status endpoint. Claiming uses one atomic
find_one_and_update, so two workers can never take the same job.

`available_at` drives everything: a queued job is available from when it was queued
(or after its retry delay); a claimed job's `available_at` is its lock expiry, so a
job whose worker crashed becomes claimable again on its own.
"""

from datetime import UTC, datetime, timedelta

from bson import ObjectId
from pymongo import ASCENDING, ReturnDocument
from pymongo.asynchronous.database import AsyncDatabase

from app.core.limits import JOB_LOCK_SECONDS, JOB_RETRY_DELAY_SECONDS
from app.models.ingest_job import IngestJob, JobStatus, NewIngestJob
from app.repositories.mongo import INGEST_JOBS, Document

CLAIMABLE = [JobStatus.QUEUED.value, JobStatus.PROCESSING.value]
CLAIM_SORT = [("available_at", ASCENDING)]


def _now() -> datetime:
    # Mongo stores milliseconds; truncating here means what `create` returns equals
    # what a later read returns.
    now = datetime.now(UTC)
    return now.replace(microsecond=now.microsecond // 1000 * 1000)


def to_job(doc: Document) -> IngestJob:
    doc = dict(doc)
    doc["id"] = str(doc.pop("_id"))
    return IngestJob.model_validate(doc)


def claim_filter(now: datetime) -> Document:
    return {"status": {"$in": CLAIMABLE}, "available_at": {"$lte": now}}


def open_filter() -> Document:
    return {"status": {"$in": CLAIMABLE}}


def active_sha_filter(sha256: str) -> Document:
    return {"sha256": sha256, "status": {"$ne": JobStatus.FAILED.value}}


class MongoIngestJobRepository:
    def __init__(self, db: AsyncDatabase[Document]) -> None:
        self._col = db[INGEST_JOBS]

    async def create(self, job: NewIngestJob) -> IngestJob:
        now = _now()
        doc: Document = {
            **job.model_dump(),
            "status": JobStatus.QUEUED.value,
            "attempts": 0,
            "available_at": now,
            "created_at": now,
            "updated_at": now,
        }
        result = await self._col.insert_one(doc)
        doc["_id"] = result.inserted_id
        return to_job(doc)

    async def get(self, job_id: str) -> IngestJob | None:
        doc = await self._col.find_one({"_id": ObjectId(job_id)})
        return to_job(doc) if doc else None

    async def find_active_by_sha(self, sha256: str) -> IngestJob | None:
        doc = await self._col.find_one(active_sha_filter(sha256))
        return to_job(doc) if doc else None

    async def claim_next(self) -> IngestJob | None:
        now = _now()
        doc = await self._col.find_one_and_update(
            claim_filter(now),
            {
                "$set": {
                    "status": JobStatus.PROCESSING.value,
                    "available_at": now + timedelta(seconds=JOB_LOCK_SECONDS),
                    "updated_at": now,
                },
                "$inc": {"attempts": 1},
            },
            sort=CLAIM_SORT,
            return_document=ReturnDocument.AFTER,
        )
        return to_job(doc) if doc else None

    async def count_open(self) -> int:
        return await self._col.count_documents(open_filter())

    async def mark_done(self, job_id: str, resume_id: str) -> None:
        await self._set(job_id, status=JobStatus.DONE.value, resume_id=resume_id)

    async def mark_failed(self, job_id: str, code: str, detail: str) -> None:
        await self._set(job_id, status=JobStatus.FAILED.value, error_code=code, error_detail=detail)

    async def retry_later(self, job_id: str, code: str, detail: str) -> None:
        await self._set(
            job_id,
            status=JobStatus.QUEUED.value,
            available_at=_now() + timedelta(seconds=JOB_RETRY_DELAY_SECONDS),
            error_code=code,
            error_detail=detail,
        )

    async def _set(self, job_id: str, **fields: object) -> None:
        await self._col.update_one(
            {"_id": ObjectId(job_id)}, {"$set": {**fields, "updated_at": _now()}}
        )
