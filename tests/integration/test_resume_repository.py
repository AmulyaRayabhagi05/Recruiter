from datetime import date

import pytest
from pymongo.asynchronous.database import AsyncDatabase

from app.core.errors import ConflictError
from app.repositories.indexes import ensure_indexes
from app.repositories.mongo import RESUMES, Document
from app.repositories.resume_repository import (
    PAGE_SORT,
    MongoResumeRepository,
    external_id_filter,
    id_filter,
    page_after_filter,
    stale_filter,
)
from scripts.synthetic_resumes import generate
from tests.fakes.fake_resume_repository import new_resume
from tests.integration.explain import assert_uses_index


@pytest.fixture
async def repo(db: AsyncDatabase[Document]) -> MongoResumeRepository:
    await ensure_indexes(db)
    return MongoResumeRepository(db)


async def test_insert_then_get_by_id_round_trips_all_fields(repo: MongoResumeRepository) -> None:
    resume = new_resume(
        external_id="E1",
        skills=["aws"],
        jobs=[{"company": "Acme", "title": "Dev", "start": date(2020, 5, 1)}],
    )
    [rid] = await repo.insert_many([resume])
    got = await repo.get_by_id(rid)
    assert got is not None
    assert got.model_dump(exclude={"id", "created_at", "updated_at"}) == resume.model_dump()
    assert got.created_at.tzinfo is not None


async def test_get_by_id_missing(repo: MongoResumeRepository) -> None:
    assert await repo.get_by_id("a" * 24) is None


async def test_get_by_external_id(repo: MongoResumeRepository) -> None:
    await repo.insert_many([new_resume(external_id="A"), new_resume(external_id="B")])
    got = await repo.get_by_external_id("B")
    assert got is not None and got.external_id == "B"
    assert await repo.get_by_external_id("C") is None


async def test_external_id_is_unique_but_optional(repo: MongoResumeRepository) -> None:
    await repo.insert_many([new_resume(), new_resume()])  # many without external_id: fine
    await repo.insert_many([new_resume(external_id="X")])
    with pytest.raises(ConflictError):
        await repo.insert_many([new_resume(external_id="X")])


async def test_list_page_walks_all_newest_first(repo: MongoResumeRepository) -> None:
    # insert_many gives one batch the same timestamp, so ordering relies on the
    # _id tie-breaker: exactly the case keyset pagination must get right.
    ids = await repo.insert_many([new_resume(f"R{i}") for i in range(7)])
    seen: list[str] = []
    after = None
    while page := await repo.list_page(3, after):
        seen += [r.id for r in page]
        after = (page[-1].updated_at, page[-1].id)
    assert seen == list(reversed(ids))


async def test_ensure_indexes_is_idempotent(db: AsyncDatabase[Document]) -> None:
    await ensure_indexes(db)
    await ensure_indexes(db)
    names = {i["name"] async for i in await db[RESUMES].list_indexes()}
    assert {"_id_", "ix_resume_external", "ix_resume_updated"} <= names


# --- every repository query must be served by an index (no COLLSCAN) ---


async def test_queries_use_indexes(
    repo: MongoResumeRepository, db: AsyncDatabase[Document]
) -> None:
    ids = await repo.insert_many(generate(200))
    col = db[RESUMES]
    first = await repo.get_by_id(ids[0])
    assert first is not None
    await assert_uses_index(col, id_filter(ids[0]))
    await assert_uses_index(col, external_id_filter("SYN-000001"))
    await assert_uses_index(col, {}, PAGE_SORT, limit=21)
    await assert_uses_index(col, page_after_filter((first.updated_at, first.id)), PAGE_SORT, 21)
    await assert_uses_index(col, stale_filter("bge", None), [("_id", 1)], limit=32)
    await assert_uses_index(col, stale_filter("bge", ids[0]), [("_id", 1)], limit=32)


async def test_embeddings_are_found_stale_replaced_and_read(repo: MongoResumeRepository) -> None:
    [old, none] = await repo.insert_many([new_resume("A"), new_resume("B")])
    await repo.set_embeddings({old: [0.5, 0.5]}, "old-model")
    stale = await repo.stale_embeddings("new-model", None, 10)
    assert [r.id for r in stale] == [old, none]
    assert [r.id for r in await repo.stale_embeddings("new-model", old, 10)] == [none]
    await repo.set_embeddings({old: [1.0, 0.0], none: [0.0, 1.0]}, "new-model")
    assert await repo.stale_embeddings("new-model", None, 10) == []
    assert await repo.get_embedding(old) == [1.0, 0.0]
    assert await repo.get_embedding("f" * 24) is None
    got = await repo.get_by_id(old)
    assert got is not None and "embedding" not in got.model_dump()  # never in API reads
