from datetime import UTC, datetime, timedelta

import pytest
from pymongo.asynchronous.database import AsyncDatabase

from app.models.ingest_job import JobStatus, NewIngestJob
from app.repositories.indexes import ensure_indexes
from app.repositories.ingest_job_repository import (
    CLAIM_SORT,
    MongoIngestJobRepository,
    active_sha_filter,
    claim_filter,
    open_filter,
)
from app.repositories.mongo import INGEST_JOBS, Document
from tests.integration.explain import assert_uses_index


@pytest.fixture
async def repo(db: AsyncDatabase[Document]) -> MongoIngestJobRepository:
    await ensure_indexes(db)
    return MongoIngestJobRepository(db)


def _job(sha: str = "a" * 64, **fields: object) -> NewIngestJob:
    return NewIngestJob.model_validate(
        {"filename": "cv.pdf", "size_bytes": 10, "sha256": sha, **fields}
    )


async def test_create_get_round_trip(repo: MongoIngestJobRepository) -> None:
    job = await repo.create(_job(external_id="E1"))
    got = await repo.get(job.id)
    assert got == job
    assert (got.status, got.attempts, got.external_id) == (JobStatus.QUEUED, 0, "E1")
    assert await repo.get("f" * 24) is None


async def test_claim_takes_oldest_once_and_locks_it(repo: MongoIngestJobRepository) -> None:
    first = await repo.create(_job("1" * 64))
    second = await repo.create(_job("2" * 64))
    a = await repo.claim_next()
    b = await repo.claim_next()
    assert a is not None and b is not None
    assert (a.id, b.id) == (first.id, second.id)
    assert (a.status, a.attempts) == (JobStatus.PROCESSING, 1)
    assert await repo.claim_next() is None  # both locked


async def test_expired_lock_is_claimable_again(
    repo: MongoIngestJobRepository, db: AsyncDatabase[Document]
) -> None:
    job = await repo.create(_job())
    await repo.claim_next()
    past = datetime.now(UTC) - timedelta(seconds=1)
    await db[INGEST_JOBS].update_one({}, {"$set": {"available_at": past}})  # worker "crashed"
    again = await repo.claim_next()
    assert again is not None and again.id == job.id and again.attempts == 2


async def test_retry_later_delays_the_job(repo: MongoIngestJobRepository) -> None:
    job = await repo.create(_job())
    await repo.claim_next()
    await repo.retry_later(job.id, "upstream_error", "429")
    got = await repo.get(job.id)
    assert got is not None and got.status is JobStatus.QUEUED and got.error_code == "upstream_error"
    assert await repo.claim_next() is None  # not before the retry delay


async def test_done_and_failed(repo: MongoIngestJobRepository) -> None:
    ok, bad = await repo.create(_job("1" * 64)), await repo.create(_job("2" * 64))
    await repo.mark_done(ok.id, "b" * 24)
    await repo.mark_failed(bad.id, "unsupported_file", "scanned")
    done, failed = await repo.get(ok.id), await repo.get(bad.id)
    assert done is not None and done.status is JobStatus.DONE and done.resume_id == "b" * 24
    assert failed is not None and failed.status is JobStatus.FAILED
    assert failed.error_code == "unsupported_file"


async def test_count_open(repo: MongoIngestJobRepository) -> None:
    a, b = await repo.create(_job("1" * 64)), await repo.create(_job("2" * 64))
    await repo.claim_next()
    assert await repo.count_open() == 2  # one queued, one processing
    await repo.mark_done(a.id, "c" * 24)
    await repo.mark_failed(b.id, "x", "y")
    assert await repo.count_open() == 0


async def test_find_active_by_sha_ignores_failed(repo: MongoIngestJobRepository) -> None:
    job = await repo.create(_job())
    assert (await repo.find_active_by_sha("a" * 64)) == job
    await repo.mark_failed(job.id, "x", "y")
    assert await repo.find_active_by_sha("a" * 64) is None


async def test_queries_use_indexes(
    repo: MongoIngestJobRepository, db: AsyncDatabase[Document]
) -> None:
    await db[INGEST_JOBS].insert_many(
        [
            {"sha256": f"{i:064x}", "status": "done", "available_at": datetime.now(UTC)}
            for i in range(50)
        ]
    )
    col = db[INGEST_JOBS]
    await assert_uses_index(col, claim_filter(datetime.now(UTC)), CLAIM_SORT, limit=1)
    await assert_uses_index(col, active_sha_filter("a" * 64))
    await assert_uses_index(col, open_filter())
