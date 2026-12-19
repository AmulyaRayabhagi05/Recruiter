"""The preloaded-set loader, with fake repositories (no database)."""

from pathlib import Path

import pytest

from app.adapters.hash_embedder import HashEmbedder
from app.adapters.heuristic_extractor import HeuristicExtractor
from app.core.limits import MAX_EXTERNAL_ID_LEN
from app.services.ingest_service import IngestService
from app.services.kb_service import KbService
from app.workers.ingest_worker import IngestWorker
from scripts.load_resumes import drain, find_pdfs, outcomes, queue_folder
from tests.fakes.fake_file_store import FakeFileStore
from tests.fakes.fake_ingest_job_repository import FakeIngestJobRepository
from tests.fakes.fake_resume_repository import FakeResumeRepository
from tests.fakes.fake_skill_repository import FakeKbCandidateRepository, FakeSkillRepository
from tests.fakes.pdf_builder import build_pdf
from tests.fakes.sample_resume import SAMPLE_TEXT


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    (tmp_path / "IT").mkdir()
    (tmp_path / "IT" / "10554236.pdf").write_bytes(build_pdf(SAMPLE_TEXT))
    (tmp_path / "20000001.PDF").write_bytes(build_pdf("Bob Stone\nSkills\nJava"))
    (tmp_path / "30000001.pdf").write_bytes(build_pdf("   "))  # scanned: no text
    (tmp_path / "renamed.pdf").write_bytes(b"MZ\x90\x00 an executable")
    (tmp_path / "notes.txt").write_text("not a resume")
    return tmp_path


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


def test_find_pdfs_includes_subfolders_and_any_case(folder: Path) -> None:
    names = [p.name for p in find_pdfs(folder)]
    assert names == ["20000001.PDF", "30000001.pdf", "10554236.pdf", "renamed.pdf"]


async def test_load_then_reload(
    folder: Path,
    service: IngestService,
    jobs: FakeIngestJobRepository,
    resumes: FakeResumeRepository,
    files: FakeFileStore,
) -> None:
    counts, job_ids = await queue_folder(service, find_pdfs(folder))
    assert counts == {"queued": 3, "rejected": 1}
    kb = KbService(FakeSkillRepository(), FakeKbCandidateRepository(), resumes)
    worker = IngestWorker(jobs, resumes, files, HeuristicExtractor(), HashEmbedder(8), kb)
    await drain(worker, jobs, poll=0)
    assert await outcomes(jobs, job_ids) == {"done": 2, "failed:unsupported_file": 1}
    stored = await resumes.get_by_external_id("10554236")
    assert stored is not None and stored.name == "Jane Doe"  # id from the file name

    again, new_ids = await queue_folder(service, find_pdfs(folder))
    assert again == {"already_loaded": 2, "queued": 1, "rejected": 1}  # failed one retried
    assert len(new_ids) == 1


async def test_same_id_with_different_bytes_is_already_loaded(
    tmp_path: Path, service: IngestService, resumes: FakeResumeRepository
) -> None:
    from tests.fakes.fake_resume_repository import new_resume

    await resumes.insert_many([new_resume(external_id="42")])
    (tmp_path / "42.pdf").write_bytes(build_pdf("A newer version"))
    counts, _ = await queue_folder(service, find_pdfs(tmp_path))
    assert counts == {"already_loaded": 1}


async def test_id_too_long_is_rejected(tmp_path: Path, service: IngestService) -> None:
    (tmp_path / ("x" * (MAX_EXTERNAL_ID_LEN + 1) + ".pdf")).write_bytes(build_pdf("A"))
    counts, _ = await queue_folder(service, find_pdfs(tmp_path))
    assert counts == {"rejected": 1}
