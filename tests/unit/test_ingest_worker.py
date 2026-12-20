import asyncio
import logging

import pytest

from app.adapters.hash_embedder import HashEmbedder
from app.adapters.heuristic_extractor import HeuristicExtractor
from app.core.errors import UpstreamError
from app.core.limits import JOB_MAX_ATTEMPTS
from app.models.ingest_job import IngestJob, JobStatus
from app.models.resume import NewResume, ResumeSections
from app.services.ingest_service import IngestService, Upload
from app.services.kb_service import KbService
from app.services.resume_text import vector_tag
from app.workers.ingest_worker import IngestWorker
from tests.fakes.fake_file_store import FakeFileStore
from tests.fakes.fake_ingest_job_repository import FakeIngestJobRepository
from tests.fakes.fake_resume_repository import FakeResumeRepository, new_resume
from tests.fakes.fake_skill_repository import FakeKbCandidateRepository, FakeSkillRepository
from tests.fakes.pdf_builder import build_pdf
from tests.fakes.sample_resume import SAMPLE_TEXT


class RecordingExtractor(HeuristicExtractor):
    def __init__(self) -> None:
        self.seen: list[str] = []

    async def extract(self, text: str, sections: ResumeSections) -> NewResume:
        self.seen.append(text)
        return await super().extract(text, sections)


class FailingExtractor:
    def __init__(self, exc: Exception) -> None:
        self.exc = exc

    async def extract(self, text: str, sections: ResumeSections) -> NewResume:
        raise self.exc


@pytest.fixture
def jobs() -> FakeIngestJobRepository:
    return FakeIngestJobRepository()


@pytest.fixture
def resumes() -> FakeResumeRepository:
    return FakeResumeRepository()


@pytest.fixture
def extractor() -> RecordingExtractor:
    return RecordingExtractor()


def _worker(
    jobs: FakeIngestJobRepository,
    resumes: FakeResumeRepository,
    files: FakeFileStore,
    extractor: object,
) -> IngestWorker:
    kb = KbService(FakeSkillRepository(), FakeKbCandidateRepository(), resumes)
    return IngestWorker(jobs, resumes, files, extractor, HashEmbedder(8), kb)  # type: ignore[arg-type]


async def _queue(
    jobs: FakeIngestJobRepository,
    resumes: FakeResumeRepository,
    files: FakeFileStore,
    text: str = SAMPLE_TEXT,
    external_id: str | None = None,
) -> IngestJob:
    service = IngestService(jobs, resumes, files)
    return (await service.accept(Upload("jane.pdf", build_pdf(text)), external_id)).job


async def test_queued_pdf_becomes_a_stored_resume(
    jobs: FakeIngestJobRepository,
    resumes: FakeResumeRepository,
    files: FakeFileStore,
    extractor: RecordingExtractor,
) -> None:
    job = await _queue(jobs, resumes, files, external_id="HR-7")
    assert await _worker(jobs, resumes, files, extractor).run_once()

    done = jobs.jobs[job.id]
    assert done.status is JobStatus.DONE and done.resume_id
    r = resumes.items[done.resume_id]
    assert r.name == "Jane Doe" and r.external_id == "HR-7"
    assert r.contact is not None and r.contact.email == "jane.doe@example.com"
    assert r.file is not None and r.file.sha256 == job.sha256
    assert r.sections is not None and r.sections.skills == "Python, AWS, Docker, k8s, Postgres"
    assert r.skills == ["python", "aws", "docker", "kubernetes", "postgresql", "fastapi", "mongodb"]
    assert "cloud" in r.skill_categories and "devops" in r.skill_ancestors
    assert len(resumes.embeddings[done.resume_id]) == 8
    assert resumes.embedded_with[done.resume_id] == vector_tag("hash-8")


async def test_contact_never_reaches_extractor_or_logs(
    jobs: FakeIngestJobRepository,
    resumes: FakeResumeRepository,
    files: FakeFileStore,
    extractor: RecordingExtractor,
    caplog: pytest.LogCaptureFixture,
) -> None:
    await _queue(jobs, resumes, files)
    with caplog.at_level(logging.DEBUG):
        await _worker(jobs, resumes, files, extractor).run_once()
    logged = " ".join(f"{r.getMessage()} {r.__dict__}" for r in caplog.records)
    for pii in ("jane.doe@example.com", "555-0147", "github.com/janedoe"):
        assert pii not in extractor.seen[0]
        assert pii not in logged


async def test_empty_queue_returns_false(
    jobs: FakeIngestJobRepository,
    resumes: FakeResumeRepository,
    files: FakeFileStore,
    extractor: RecordingExtractor,
) -> None:
    assert not await _worker(jobs, resumes, files, extractor).run_once()


async def test_unreadable_pdf_fails_with_its_code(
    jobs: FakeIngestJobRepository,
    resumes: FakeResumeRepository,
    files: FakeFileStore,
    extractor: RecordingExtractor,
) -> None:
    job = await _queue(jobs, resumes, files, text="   ")  # no text layer
    await _worker(jobs, resumes, files, extractor).run_once()
    assert jobs.jobs[job.id].status is JobStatus.FAILED
    assert jobs.jobs[job.id].error_code == "unsupported_file"


async def test_upstream_error_retries_then_fails(
    jobs: FakeIngestJobRepository, resumes: FakeResumeRepository, files: FakeFileStore
) -> None:
    job = await _queue(jobs, resumes, files)
    worker = _worker(jobs, resumes, files, FailingExtractor(UpstreamError("429")))
    for attempt in range(1, JOB_MAX_ATTEMPTS):
        await worker.run_once()
        assert jobs.jobs[job.id].status is JobStatus.QUEUED, attempt
    await worker.run_once()
    final = jobs.jobs[job.id]
    assert (final.status, final.error_code, final.attempts) == (
        JobStatus.FAILED,
        "upstream_error",
        JOB_MAX_ATTEMPTS,
    )


async def test_unexpected_error_fails_as_internal(
    jobs: FakeIngestJobRepository, resumes: FakeResumeRepository, files: FakeFileStore
) -> None:
    job = await _queue(jobs, resumes, files)
    await _worker(jobs, resumes, files, FailingExtractor(RuntimeError("bug"))).run_once()
    assert jobs.jobs[job.id].error_code == "internal_error"
    assert jobs.jobs[job.id].error_detail == "RuntimeError"


async def test_external_id_taken_meanwhile_fails_as_conflict(
    jobs: FakeIngestJobRepository,
    resumes: FakeResumeRepository,
    files: FakeFileStore,
    extractor: RecordingExtractor,
) -> None:
    job = await _queue(jobs, resumes, files, external_id="HR-1")
    await resumes.insert_many([new_resume(external_id="HR-1")])  # raced in after upload
    await _worker(jobs, resumes, files, extractor).run_once()
    assert jobs.jobs[job.id].error_code == "conflict"


async def test_job_over_attempt_limit_is_failed_without_processing(
    jobs: FakeIngestJobRepository,
    resumes: FakeResumeRepository,
    files: FakeFileStore,
    extractor: RecordingExtractor,
) -> None:
    job = await _queue(jobs, resumes, files)
    jobs._update(job.id, attempts=JOB_MAX_ATTEMPTS)  # crashed workers used them all
    await _worker(jobs, resumes, files, extractor).run_once()
    assert jobs.jobs[job.id].error_code == "too_many_attempts"
    assert extractor.seen == []


async def test_run_forever_processes_then_stops(
    jobs: FakeIngestJobRepository,
    resumes: FakeResumeRepository,
    files: FakeFileStore,
    extractor: RecordingExtractor,
) -> None:
    job = await _queue(jobs, resumes, files)
    stop = asyncio.Event()
    task = asyncio.create_task(_worker(jobs, resumes, files, extractor).run_forever(stop))
    for _ in range(100):
        if jobs.jobs[job.id].status is JobStatus.DONE:
            break
        await asyncio.sleep(0.01)
    stop.set()
    await asyncio.wait_for(task, 1)
    assert jobs.jobs[job.id].status is JobStatus.DONE


async def test_run_forever_survives_loop_errors(
    monkeypatch: pytest.MonkeyPatch, extractor: RecordingExtractor, files: FakeFileStore
) -> None:
    calls = 0

    class BrokenJobs(FakeIngestJobRepository):
        async def claim_next(self) -> IngestJob | None:
            nonlocal calls
            calls += 1
            raise ConnectionError("db asleep")

    monkeypatch.setattr("app.workers.ingest_worker.WORKER_IDLE_POLL_SECONDS", 0.01)
    stop = asyncio.Event()
    worker = _worker(BrokenJobs(), FakeResumeRepository(), files, extractor)
    task = asyncio.create_task(worker.run_forever(stop))
    await asyncio.sleep(0.05)
    stop.set()
    await asyncio.wait_for(task, 1)
    assert calls >= 2  # kept polling after the first failure
