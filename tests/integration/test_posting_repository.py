from datetime import UTC, datetime

import pytest
from pymongo.asynchronous.database import AsyncDatabase

from app.models.posting import NewPosting, Requirements, ShortlistEntry
from app.repositories.indexes import ensure_indexes
from app.repositories.mongo import JOB_POSTINGS, Document
from app.repositories.posting_repository import (
    PAGE_SORT,
    MongoPostingRepository,
    id_filter,
    note_filter,
    room_filter,
)
from app.repositories.resume_repository import page_after_filter
from tests.integration.explain import assert_uses_index

MISSING = "f" * 24


@pytest.fixture
async def repo(db: AsyncDatabase[Document]) -> MongoPostingRepository:
    await ensure_indexes(db)
    return MongoPostingRepository(db)


def _entry(resume_id: str, note: str = "") -> ShortlistEntry:
    return ShortlistEntry(resume_id=resume_id, note=note, added_at=datetime.now(UTC), name="A")


async def test_round_trip_update_list_delete(repo: MongoPostingRepository) -> None:
    job = await repo.create(NewPosting(title="SRE", requirements=Requirements(skills=["go"])))
    assert await repo.get(job.id) == job
    changed = await repo.update(job.id, {"title": "Senior SRE"})
    assert changed and changed.title == "Senior SRE" and changed.updated_at >= job.updated_at
    other = await repo.create(NewPosting(title="Data Engineer"))
    first = await repo.list_page(1, None)
    assert [p.id for p in first] == [other.id]
    rest = await repo.list_page(5, (first[0].updated_at, first[0].id))
    assert [(p.id, p.shortlisted) for p in rest] == [(job.id, 0)]
    assert await repo.delete(job.id) and not await repo.delete(job.id)
    assert await repo.get(job.id) is None and await repo.update(job.id, {"title": "x"}) is None


async def test_shortlist_adds_once_changes_notes_and_stops_at_the_cap(
    repo: MongoPostingRepository,
) -> None:
    job = await repo.create(NewPosting(title="SRE"))
    a, b, c = "a" * 24, "b" * 24, "c" * 24
    assert await repo.put_shortlisted(job.id, _entry(a, "first"), cap=2)
    assert await repo.put_shortlisted(job.id, _entry(a, "second"), cap=2)
    assert await repo.put_shortlisted(job.id, _entry(b), cap=2)
    assert not await repo.put_shortlisted(job.id, _entry(c), cap=2)  # full
    assert await repo.put_shortlisted(job.id, _entry(a, "third"), cap=2)  # notes still change
    got = await repo.get(job.id)
    assert got and [(e.resume_id, e.note) for e in got.shortlist] == [(a, "third"), (b, "")]
    assert await repo.remove_shortlisted(job.id, a)
    got = await repo.get(job.id)
    assert got and [e.resume_id for e in got.shortlist] == [b]
    assert not await repo.put_shortlisted(MISSING, _entry(a), cap=2)
    assert not await repo.remove_shortlisted(MISSING, a)


async def test_queries_use_indexes(db: AsyncDatabase[Document]) -> None:
    await ensure_indexes(db)
    col = db[JOB_POSTINGS]
    await assert_uses_index(col, {}, PAGE_SORT, limit=20)
    await assert_uses_index(col, page_after_filter((datetime.now(UTC), MISSING)), PAGE_SORT, 20)
    for query in (
        id_filter(MISSING),
        note_filter(MISSING, MISSING),
        room_filter(MISSING, MISSING, 5),
    ):
        await assert_uses_index(col, query)
