import base64

import pytest

from app.core.errors import InputValidationError, NotFoundError
from app.core.limits import MAX_PAGE_SIZE
from app.services.ingest_service import pdf_key
from app.services.resume_service import ResumeService, decode_cursor, encode_cursor
from tests.fakes.fake_file_store import FakeFileStore
from tests.fakes.fake_resume_repository import FakeResumeRepository, new_resume


@pytest.fixture
def repo() -> FakeResumeRepository:
    return FakeResumeRepository()


@pytest.fixture
def service(repo: FakeResumeRepository, files: FakeFileStore) -> ResumeService:
    return ResumeService(repo, files)


async def test_get_returns_resume(repo: FakeResumeRepository, service: ResumeService) -> None:
    [rid] = await repo.insert_many([new_resume("Grace Hopper")])
    assert (await service.get(rid)).name == "Grace Hopper"


async def test_get_missing_raises_not_found(service: ResumeService) -> None:
    with pytest.raises(NotFoundError):
        await service.get("0" * 24)


async def test_get_by_external_id(repo: FakeResumeRepository, service: ResumeService) -> None:
    await repo.insert_many([new_resume(external_id="EXT-1"), new_resume(external_id="EXT-2")])
    assert (await service.get_by_external_id("EXT-2")).external_id == "EXT-2"


async def test_get_by_external_id_missing_raises_not_found(service: ResumeService) -> None:
    with pytest.raises(NotFoundError):
        await service.get_by_external_id("nope")


async def test_pages_walk_every_resume_once_newest_first(
    repo: FakeResumeRepository, service: ResumeService
) -> None:
    ids = await repo.insert_many([new_resume(f"R{i}") for i in range(7)])
    seen: list[str] = []
    cursor = None
    while True:
        page = await service.list_page(3, cursor)
        seen += [r.id for r in page.items]
        if page.next_cursor is None:
            break
        cursor = page.next_cursor
    assert seen == list(reversed(ids))


async def test_last_full_page_has_no_next_cursor(
    repo: FakeResumeRepository, service: ResumeService
) -> None:
    await repo.insert_many([new_resume() for _ in range(3)])
    page = await service.list_page(3, None)
    assert len(page.items) == 3
    assert page.next_cursor is None


async def test_empty_collection(service: ResumeService) -> None:
    page = await service.list_page(10, None)
    assert page.items == []
    assert page.next_cursor is None


@pytest.mark.parametrize("limit", [0, -1, MAX_PAGE_SIZE + 1])
async def test_limit_out_of_range_is_rejected(service: ResumeService, limit: int) -> None:
    with pytest.raises(InputValidationError, match="limit"):
        await service.list_page(limit, None)


async def test_cursor_round_trips(repo: FakeResumeRepository) -> None:
    [rid] = await repo.insert_many([new_resume()])
    resume = repo.items[rid]
    assert decode_cursor(encode_cursor(resume)) == (resume.updated_at, resume.id)


def _b64(raw: str) -> str:
    return base64.urlsafe_b64encode(raw.encode()).decode()


@pytest.mark.parametrize(
    "cursor",
    [
        "not-base64!!",
        _b64("no-separator"),
        _b64("not-a-date|" + "a" * 24),
        _b64("2026-01-01T00:00:00+00:00|short"),
        _b64("2026-01-01T00:00:00+00:00|" + "z" * 24),
        _b64("2026-01-01T00:00:00|" + "a" * 24),  # naive datetime
        base64.urlsafe_b64encode(b"\xff\xfe").decode(),
    ],
)
def test_bad_cursor_is_rejected(cursor: str) -> None:
    with pytest.raises(InputValidationError, match="cursor"):
        decode_cursor(cursor)


FILE = {"filename": "cv.pdf", "size_bytes": 3, "sha256": "ab" * 32}


async def test_get_file_returns_metadata_and_bytes(
    repo: FakeResumeRepository, files: FakeFileStore, service: ResumeService
) -> None:
    [rid] = await repo.insert_many([new_resume(file=FILE)])
    files.files[pdf_key(FILE["sha256"])] = b"pdf"
    meta, data = await service.get_file(rid)
    assert (meta.filename, data) == ("cv.pdf", b"pdf")


async def test_get_file_without_upload_is_not_found(
    repo: FakeResumeRepository, service: ResumeService
) -> None:
    [rid] = await repo.insert_many([new_resume()])  # e.g. seeded, never uploaded
    with pytest.raises(NotFoundError, match="no uploaded file"):
        await service.get_file(rid)
