"""The real app (lifespan, indexes on startup, dependencies) against local Atlas."""

import time
import uuid
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pymongo import MongoClient

from app.core.config import get_settings
from app.main import create_app
from app.repositories.indexes import wait_until_searchable
from app.repositories.resume_repository import MongoResumeRepository
from app.repositories.skill_repository import MongoSkillRepository
from app.services.kb_core import core_skills
from tests.fakes.fake_resume_repository import new_resume
from tests.fakes.pdf_builder import build_pdf
from tests.fakes.sample_resume import SAMPLE_TEXT
from tests.integration.conftest import SEARCH_WAIT_S, TEST_URI


@pytest.fixture
def live_client(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[TestClient]:
    db_name = f"test_app_{uuid.uuid4().hex[:8]}"
    monkeypatch.setenv("MONGODB_URI", TEST_URI)
    monkeypatch.setenv("MONGODB_DB", db_name)
    monkeypatch.setenv("FILE_STORE_DIR", str(tmp_path))
    get_settings.cache_clear()
    with TestClient(create_app()) as client:  # `with` runs the lifespan
        yield client
    with MongoClient(TEST_URI) as sync:
        sync.drop_database(db_name)


def test_startup_creates_indexes_and_reports_ready(live_client: TestClient) -> None:
    assert live_client.get("/api/v1/health/ready").json() == {"status": "ready"}
    db = live_client.app.state.db  # type: ignore[attr-defined]

    async def index_names() -> set[str]:
        return {i["name"] async for i in await db.resumes.list_indexes()}

    names = live_client.portal.call(index_names)  # type: ignore[union-attr]
    assert {"ix_resume_external", "ix_resume_updated"} <= names


def test_get_inserted_resume_over_http(live_client: TestClient) -> None:
    repo = MongoResumeRepository(live_client.app.state.db)  # type: ignore[attr-defined]
    [rid] = live_client.portal.call(repo.insert_many, [new_resume("Linus", external_id="L1")])  # type: ignore[union-attr]
    assert live_client.get(f"/api/v1/resumes/{rid}").json()["name"] == "Linus"
    assert live_client.get("/api/v1/resumes/by-external-id/L1").json()["id"] == rid
    assert live_client.get("/api/v1/resumes").json()["items"][0]["id"] == rid


def test_upload_is_processed_by_the_worker_end_to_end(live_client: TestClient) -> None:
    kb = MongoSkillRepository(live_client.app.state.db)  # type: ignore[attr-defined]
    live_client.portal.call(kb.replace_all, list(core_skills().values()))  # type: ignore[union-attr]
    pdf = build_pdf(SAMPLE_TEXT)
    res = live_client.post(
        "/api/v1/resumes", files={"file": ("jane.pdf", pdf)}, data={"external_id": "J1"}
    )
    assert res.status_code == 202
    job_url = f"/api/v1/ingest-jobs/{res.json()['job']['id']}"
    deadline = time.monotonic() + 15
    while (job := live_client.get(job_url).json())["status"] != "done":
        assert job["status"] != "failed", job
        assert time.monotonic() < deadline, "worker did not finish in time"
        time.sleep(0.1)

    resume = live_client.get(f"/api/v1/resumes/{job['resume_id']}").json()
    assert resume["name"] == "Jane Doe" and resume["external_id"] == "J1"
    assert resume["contact"]["email"] == "jane.doe@example.com"
    assert resume["skills"][:2] == ["python", "aws"] and "cloud" in resume["skill_categories"]
    assert resume["certifications"][0]["skills"] == ["aws"]
    assert "embedding" not in resume
    assert live_client.get(f"/api/v1/resumes/{job['resume_id']}/file").content == pdf
    again = live_client.post("/api/v1/resumes", files={"file": ("copy.pdf", pdf)})
    assert again.status_code == 200 and again.json()["duplicate"] is True

    # Searchable once Atlas Search catches up (the app created the index at startup).
    db = live_client.app.state.db  # type: ignore[attr-defined]
    live_client.portal.call(wait_until_searchable, db, 1, SEARCH_WAIT_S)  # type: ignore[union-attr]
    body = {"q": "python", "filters": {"skills": ["Amazon Web Services"]}}
    found = live_client.post("/api/v1/search/keyword", json=body).json()
    assert [h["id"] for h in found["items"]] == [job["resume_id"]]
    # ATS rule: Python is credited through FastAPI in Projects (parent), AWS only through the
    # certification, so neither earns full skill credit. Contact never leaves the repository.
    match = found["items"][0]["match"]
    vias = {m["skill"]: m["via"] for m in match["matched"]}
    assert vias == {"python": "parent", "aws": "certified"} and match["total"] == 62
    assert "contact" not in found["items"][0]


def test_ready_reports_502_when_database_is_unreachable(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MONGODB_URI", "mongodb://127.0.0.1:1/?serverSelectionTimeoutMS=300")
    get_settings.cache_clear()
    with TestClient(create_app(), raise_server_exceptions=False) as client:
        res = client.get("/api/v1/health/ready")
    assert res.status_code == 502
    assert res.json()["code"] == "upstream_error"
