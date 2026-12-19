import asyncio

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.dependencies import get_resume_repository
from app.core.errors import PROBLEM_JSON
from app.core.limits import MAX_EXTERNAL_ID_LEN, MAX_PAGE_SIZE
from tests.fakes.fake_resume_repository import FakeResumeRepository, new_resume


@pytest.fixture
def repo(app: FastAPI) -> FakeResumeRepository:
    fake = FakeResumeRepository()
    app.dependency_overrides[get_resume_repository] = lambda: fake
    return fake


def _seed(repo: FakeResumeRepository, count: int, **fields: object) -> list[str]:
    return asyncio.run(repo.insert_many([new_resume(f"R{i}", **fields) for i in range(count)]))


def test_get_by_id(client: TestClient, repo: FakeResumeRepository) -> None:
    [rid] = _seed(repo, 1, skills=["aws"], jobs=[{"company": "Acme", "title": "SRE"}])
    res = client.get(f"/api/v1/resumes/{rid}")
    assert res.status_code == 200
    body = res.json()
    assert body["id"] == rid
    assert body["skills"] == ["aws"]
    assert body["jobs"][0]["company"] == "Acme"


def test_get_by_id_not_found(client: TestClient, repo: FakeResumeRepository) -> None:
    res = client.get("/api/v1/resumes/" + "a" * 24)
    assert res.status_code == 404
    assert res.headers["content-type"] == PROBLEM_JSON
    assert res.json()["code"] == "not_found"


@pytest.mark.parametrize("bad_id", ["123", "A" * 24, "g" * 24, "a" * 25])
def test_malformed_id_is_422(client: TestClient, repo: FakeResumeRepository, bad_id: str) -> None:
    res = client.get(f"/api/v1/resumes/{bad_id}")
    assert res.status_code == 422
    assert res.json()["code"] == "invalid_request"


def test_get_by_external_id(client: TestClient, repo: FakeResumeRepository) -> None:
    _seed(repo, 1, external_id="HR-42")
    res = client.get("/api/v1/resumes/by-external-id/HR-42")
    assert res.status_code == 200
    assert res.json()["external_id"] == "HR-42"


def test_external_id_not_found(client: TestClient, repo: FakeResumeRepository) -> None:
    assert client.get("/api/v1/resumes/by-external-id/missing").status_code == 404


def test_external_id_too_long_is_422(client: TestClient, repo: FakeResumeRepository) -> None:
    res = client.get("/api/v1/resumes/by-external-id/" + "x" * (MAX_EXTERNAL_ID_LEN + 1))
    assert res.status_code == 422


def test_list_default_page_and_cursor(client: TestClient, repo: FakeResumeRepository) -> None:
    _seed(repo, 25)
    first = client.get("/api/v1/resumes").json()
    assert len(first["items"]) == 20
    second = client.get("/api/v1/resumes", params={"cursor": first["next_cursor"]}).json()
    assert len(second["items"]) == 5
    assert second["next_cursor"] is None


@pytest.mark.parametrize("limit", [0, MAX_PAGE_SIZE + 1])
def test_list_limit_bounds(client: TestClient, repo: FakeResumeRepository, limit: int) -> None:
    res = client.get("/api/v1/resumes", params={"limit": limit})
    assert res.status_code == 422


def test_list_max_limit_allowed(client: TestClient, repo: FakeResumeRepository) -> None:
    _seed(repo, MAX_PAGE_SIZE + 5)
    res = client.get("/api/v1/resumes", params={"limit": MAX_PAGE_SIZE})
    assert len(res.json()["items"]) == MAX_PAGE_SIZE


def test_list_bad_cursor_is_422(client: TestClient, repo: FakeResumeRepository) -> None:
    res = client.get("/api/v1/resumes", params={"cursor": "garbage"})
    assert res.status_code == 422
    assert res.json()["code"] == "invalid_input"
