"""The real app (lifespan, indexes on startup, dependencies) against local Atlas."""

import uuid
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from pymongo import MongoClient

from app.core.config import get_settings
from app.main import create_app
from app.repositories.resume_repository import MongoResumeRepository
from tests.fakes.fake_resume_repository import new_resume
from tests.integration.conftest import TEST_URI


@pytest.fixture
def live_client(monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    db_name = f"test_app_{uuid.uuid4().hex[:8]}"
    monkeypatch.setenv("MONGODB_URI", TEST_URI)
    monkeypatch.setenv("MONGODB_DB", db_name)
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


def test_ready_reports_502_when_database_is_unreachable(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MONGODB_URI", "mongodb://127.0.0.1:1/?serverSelectionTimeoutMS=300")
    get_settings.cache_clear()
    with TestClient(create_app(), raise_server_exceptions=False) as client:
        res = client.get("/api/v1/health/ready")
    assert res.status_code == 502
    assert res.json()["code"] == "upstream_error"
