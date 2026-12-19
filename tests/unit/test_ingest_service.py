import hashlib

import pytest

from app.core.errors import (
    ConflictError,
    InputValidationError,
    NotFoundError,
    PayloadTooLargeError,
    UnsupportedFileError,
)
from app.core.limits import MAX_BULK_FILES, MAX_FILENAME_LEN, MAX_UPLOAD_BYTES
from app.models.ingest_job import JobStatus
from app.services.ingest_service import IngestService, Upload, clean_filename, pdf_key
from tests.fakes.fake_file_store import FakeFileStore
from tests.fakes.fake_ingest_job_repository import FakeIngestJobRepository
from tests.fakes.fake_resume_repository import FakeResumeRepository, new_resume
from tests.fakes.pdf_builder import build_pdf

PDF = build_pdf("Jane Doe")


@pytest.fixture
def jobs() -> FakeIngestJobRepository:
    return FakeIngestJobRepository()


@pytest.fixture
def resumes() -> FakeResumeRepository:
    return FakeResumeRepository()


@pytest.fixture
def service(
    jobs: FakeIngestJobRepository, resumes: FakeResumeRepository, files: FakeFileStore
) -> IngestService:
    return IngestService(jobs, resumes, files)


async def test_accept_stores_file_and_queues_job(
    service: IngestService, files: FakeFileStore
) -> None:
    accepted = await service.accept(Upload("cv.pdf", PDF), external_id="HR-1")
    sha = hashlib.sha256(PDF).hexdigest()
    assert not accepted.duplicate
    job = accepted.job
    assert (job.status, job.sha256, job.size_bytes) == (JobStatus.QUEUED, sha, len(PDF))
    assert (job.filename, job.external_id) == ("cv.pdf", "HR-1")
    assert files.files[pdf_key(sha)] == PDF


async def test_same_file_twice_returns_first_job(
    service: IngestService, jobs: FakeIngestJobRepository
) -> None:
    first = await service.accept(Upload("a.pdf", PDF))
    again = await service.accept(Upload("renamed.pdf", PDF))
    assert again.duplicate and again.job.id == first.job.id
    assert len(jobs.jobs) == 1


async def test_failed_job_does_not_block_reupload(
    service: IngestService, jobs: FakeIngestJobRepository
) -> None:
    first = await service.accept(Upload("a.pdf", PDF))
    await jobs.mark_failed(first.job.id, "unsupported_file", "x")
    assert not (await service.accept(Upload("a.pdf", PDF))).duplicate


async def test_renamed_exe_is_rejected(service: IngestService, files: FakeFileStore) -> None:
    with pytest.raises(UnsupportedFileError):
        await service.accept(Upload("cv.pdf", b"MZ\x90\x00 an executable"))
    assert files.files == {}


async def test_oversize_is_rejected(service: IngestService) -> None:
    with pytest.raises(PayloadTooLargeError, match="10 MB"):
        await service.accept(Upload("big.pdf", PDF + b"0" * MAX_UPLOAD_BYTES))


async def test_external_id_in_use_is_conflict(
    service: IngestService, resumes: FakeResumeRepository
) -> None:
    await resumes.insert_many([new_resume(external_id="HR-1")])
    with pytest.raises(ConflictError):
        await service.accept(Upload("cv.pdf", PDF), external_id="HR-1")


async def test_bulk_queues_each_file(service: IngestService) -> None:
    uploads = [Upload(f"{i}.pdf", build_pdf(f"R{i}")) for i in range(3)]
    result = await service.accept_bulk(uploads)
    assert [i.job.filename for i in result.items] == ["0.pdf", "1.pdf", "2.pdf"]


async def test_bulk_one_bad_file_queues_nothing(
    service: IngestService, jobs: FakeIngestJobRepository
) -> None:
    with pytest.raises(UnsupportedFileError):
        await service.accept_bulk([Upload("ok.pdf", PDF), Upload("bad.pdf", b"nope")])
    assert jobs.jobs == {}


@pytest.mark.parametrize("count", [0, MAX_BULK_FILES + 1])
async def test_bulk_file_count_limits(service: IngestService, count: int) -> None:
    with pytest.raises(InputValidationError):
        await service.accept_bulk([Upload("a.pdf", PDF)] * count)


async def test_get_job(service: IngestService) -> None:
    accepted = await service.accept(Upload("cv.pdf", PDF))
    assert (await service.get_job(accepted.job.id)).id == accepted.job.id
    with pytest.raises(NotFoundError):
        await service.get_job("f" * 24)


@pytest.mark.parametrize(
    ("raw", "clean"),
    [
        ("cv.pdf", "cv.pdf"),
        ("C:\\Users\\me\\cv.pdf", "cv.pdf"),
        ("../../etc/passwd", "passwd"),
        ("", "resume.pdf"),
        (None, "resume.pdf"),
        ("x" * 500, "x" * MAX_FILENAME_LEN),
    ],
)
def test_clean_filename(raw: str | None, clean: str) -> None:
    assert clean_filename(raw) == clean
