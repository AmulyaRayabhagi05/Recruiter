import asyncio

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.dependencies import get_ingest_job_repository, get_resume_repository
from app.core.errors import PROBLEM_JSON
from app.core.limits import MAX_UPLOAD_BYTES
from app.services.ingest_service import pdf_key
from tests.fakes.fake_file_store import FakeFileStore
from tests.fakes.fake_ingest_job_repository import FakeIngestJobRepository
from tests.fakes.fake_resume_repository import FakeResumeRepository, new_resume
from tests.fakes.pdf_builder import build_pdf

PDF = build_pdf("Jane Doe")


@pytest.fixture
def jobs(app: FastAPI) -> FakeIngestJobRepository:
    fake = FakeIngestJobRepository()
    app.dependency_overrides[get_ingest_job_repository] = lambda: fake
    return fake


@pytest.fixture
def resumes(app: FastAPI) -> FakeResumeRepository:
    fake = FakeResumeRepository()
    app.dependency_overrides[get_resume_repository] = lambda: fake
    return fake


@pytest.fixture
def fakes(jobs: FakeIngestJobRepository, resumes: FakeResumeRepository) -> None:
    """Both repositories faked (requested by every test that reaches the service)."""


@pytest.mark.usefixtures("fakes")
def test_upload_is_accepted_then_job_can_be_polled(client: TestClient) -> None:
    res = client.post(
        "/api/v1/resumes", files={"file": ("cv.pdf", PDF)}, data={"external_id": "HR-1"}
    )
    assert res.status_code == 202
    body = res.json()
    assert body["duplicate"] is False
    assert body["job"]["status"] == "queued" and body["job"]["external_id"] == "HR-1"

    job = client.get(f"/api/v1/ingest-jobs/{body['job']['id']}")
    assert job.status_code == 200 and job.json()["filename"] == "cv.pdf"


@pytest.mark.usefixtures("fakes")
def test_same_file_again_is_200_duplicate(client: TestClient) -> None:
    first = client.post("/api/v1/resumes", files={"file": ("a.pdf", PDF)})
    again = client.post("/api/v1/resumes", files={"file": ("b.pdf", PDF)})
    assert again.status_code == 200
    assert again.json()["duplicate"] is True
    assert again.json()["job"]["id"] == first.json()["job"]["id"]


@pytest.mark.usefixtures("fakes")
@pytest.mark.parametrize(
    ("data", "status", "code"),
    [
        (b"MZ\x90\x00 renamed exe", 415, "unsupported_file"),
        (PDF + b"0" * MAX_UPLOAD_BYTES, 413, "payload_too_large"),
    ],
)
def test_bad_files_are_rejected(client: TestClient, data: bytes, status: int, code: str) -> None:
    res = client.post("/api/v1/resumes", files={"file": ("cv.pdf", data)})
    assert res.status_code == status
    assert res.headers["content-type"] == PROBLEM_JSON
    assert res.json()["code"] == code


@pytest.mark.usefixtures("fakes")
def test_missing_file_is_422(client: TestClient) -> None:
    assert client.post("/api/v1/resumes", data={"external_id": "x"}).status_code == 422


def test_external_id_in_use_is_409(
    client: TestClient, jobs: FakeIngestJobRepository, resumes: FakeResumeRepository
) -> None:
    asyncio.run(resumes.insert_many([new_resume(external_id="HR-1")]))
    res = client.post(
        "/api/v1/resumes", files={"file": ("cv.pdf", PDF)}, data={"external_id": "HR-1"}
    )
    assert res.status_code == 409 and res.json()["code"] == "conflict"


@pytest.mark.usefixtures("fakes")
def test_bulk_upload(client: TestClient) -> None:
    files = [("files", (f"{i}.pdf", build_pdf(f"R{i}"))) for i in range(3)]
    res = client.post("/api/v1/resumes/bulk", files=files)
    assert res.status_code == 202
    assert len(res.json()["items"]) == 3


@pytest.mark.usefixtures("fakes")
def test_job_not_found_and_malformed_id(client: TestClient) -> None:
    assert client.get("/api/v1/ingest-jobs/" + "a" * 24).status_code == 404
    assert client.get("/api/v1/ingest-jobs/nope").status_code == 422


@pytest.mark.usefixtures("fakes")
def test_api_key_required_when_configured(
    monkeypatch: pytest.MonkeyPatch, client: TestClient
) -> None:
    monkeypatch.setenv("API_KEY", "s3cret")
    from app.core.config import get_settings

    get_settings.cache_clear()
    send = {"files": {"file": ("cv.pdf", PDF)}}
    assert client.post("/api/v1/resumes", **send).status_code == 401
    wrong = client.post("/api/v1/resumes", headers={"X-API-Key": "nope"}, **send)
    assert wrong.status_code == 401 and wrong.json()["code"] == "unauthorized"
    ok = client.post("/api/v1/resumes", headers={"X-API-Key": "s3cret"}, **send)
    assert ok.status_code == 202
    bulk = client.post("/api/v1/resumes/bulk", files=[("files", ("a.pdf", PDF))])
    assert bulk.status_code == 401


def test_download_original_pdf(
    client: TestClient, resumes: FakeResumeRepository, files: FakeFileStore
) -> None:
    sha = "ab" * 32
    meta = {"filename": "Jane Doe (CV).pdf", "size_bytes": len(PDF), "sha256": sha}
    [rid] = asyncio.run(resumes.insert_many([new_resume(file=meta)]))
    files.files[pdf_key(sha)] = PDF
    res = client.get(f"/api/v1/resumes/{rid}/file")
    assert res.status_code == 200
    assert res.content == PDF
    assert res.headers["content-type"] == "application/pdf"
    assert res.headers["content-disposition"] == (
        "attachment; filename*=UTF-8''Jane%20Doe%20%28CV%29.pdf"
    )
    # inline: shown in the browser (the UI's preview), same file and name.
    shown = client.get(f"/api/v1/resumes/{rid}/file?inline=true")
    assert shown.content == PDF
    assert shown.headers["content-disposition"].startswith("inline; filename*=")


def test_download_without_file_is_404(client: TestClient, resumes: FakeResumeRepository) -> None:
    [rid] = asyncio.run(resumes.insert_many([new_resume()]))
    assert client.get(f"/api/v1/resumes/{rid}/file").status_code == 404
