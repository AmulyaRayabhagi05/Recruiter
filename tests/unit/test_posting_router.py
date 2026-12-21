import asyncio

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.dependencies import (
    get_kb_candidate_repository,
    get_posting_repository,
    get_resume_repository,
    get_search_repository,
    get_skill_repository,
)
from app.core.limits import MAX_JD_CHARS, MAX_NOTE_LEN
from tests.fakes.fake_posting_repository import FakePostingRepository
from tests.fakes.fake_resume_repository import FakeResumeRepository, new_resume
from tests.fakes.fake_search_repository import FakeSearchRepository, row
from tests.fakes.fake_skill_repository import FakeKbCandidateRepository, FakeSkillRepository

URL = "/api/v1/jobs"
MISSING = "f" * 24


@pytest.fixture
def resumes(app: FastAPI) -> FakeResumeRepository:
    fake = FakeResumeRepository()
    asyncio.run(fake.insert_many([new_resume()]))
    app.dependency_overrides[get_resume_repository] = lambda: fake
    return fake


@pytest.fixture(autouse=True)
def fakes(app: FastAPI, resumes: FakeResumeRepository) -> None:
    postings = FakePostingRepository()
    search = FakeSearchRepository([row(1, skills=["python"], evidenced_skills=["python"]), row(2)])
    app.dependency_overrides[get_skill_repository] = lambda: FakeSkillRepository()
    app.dependency_overrides[get_kb_candidate_repository] = lambda: FakeKbCandidateRepository()
    app.dependency_overrides[get_posting_repository] = lambda: postings
    app.dependency_overrides[get_search_repository] = lambda: search


def test_read_then_match(client: TestClient) -> None:
    read = client.post(f"{URL}/read", json={"text": "Backend Engineer\nPython\nNice to have:\nGo"})
    assert read.status_code == 200
    body = read.json()
    assert body["read_by"] == "rules"
    assert (body["requirements"]["skills"], body["requirements"]["nice_to_have"]) == (
        ["python"],
        ["go"],
    )
    match = client.post(f"{URL}/match", json={"requirements": body["requirements"], "limit": 5})
    assert match.status_code == 200
    first = match.json()["items"][0]
    assert first["id"] == row(1).id and first["match"]["missing"] == []


def test_save_list_edit_shortlist_and_delete(
    client: TestClient, resumes: FakeResumeRepository
) -> None:
    [resume_id] = list(resumes.items)
    created = client.post(URL, json={"title": "Backend Engineer", "text": "Python"})
    assert created.status_code == 201
    job_id = created.json()["id"]
    assert client.get(URL).json()["items"][0]["id"] == job_id
    edited = client.patch(f"{URL}/{job_id}", json={"requirements": {"skills": ["python"]}})
    assert edited.json()["requirements"]["skills"] == ["python"]
    put = client.put(f"{URL}/{job_id}/shortlist/{resume_id}", json={"note": "call back"})
    assert put.status_code == 200
    assert put.json()["shortlist"][0] | {"added_at": None} == {
        "resume_id": resume_id,
        "note": "call back",
        "added_at": None,
        "name": "Ada Lovelace",
        "headline": None,
    }
    no_body = client.put(f"{URL}/{job_id}/shortlist/{resume_id}")
    assert no_body.json()["shortlist"][0]["note"] == ""
    assert client.get(f"{URL}/{job_id}").json()["shortlist"][0]["resume_id"] == resume_id
    assert client.delete(f"{URL}/{job_id}/shortlist/{resume_id}").json()["shortlist"] == []
    assert client.delete(f"{URL}/{job_id}").status_code == 204
    assert client.get(f"{URL}/{job_id}").status_code == 404


@pytest.mark.parametrize(
    ("method", "path", "body"),
    [
        ("post", "/read", {"text": ""}),
        ("post", "/read", {"text": "x" * (MAX_JD_CHARS + 1)}),
        ("post", "", {"title": ""}),
        ("post", "/match", {"requirements": {"min_years": -1}}),
        ("post", "/match", {"requirements": {}, "extra": 1}),
        ("get", "/not-an-id", None),
        ("put", f"/{MISSING}/shortlist/{MISSING}", {"note": "x" * (MAX_NOTE_LEN + 1)}),
    ],
)
def test_bad_input_is_422(client: TestClient, method: str, path: str, body: object) -> None:
    res = client.request(method, f"{URL}{path}", json=body)
    assert res.status_code == 422


def test_missing_job_is_404(client: TestClient, resumes: FakeResumeRepository) -> None:
    [resume_id] = list(resumes.items)
    assert client.get(f"{URL}/{MISSING}").status_code == 404
    assert client.patch(f"{URL}/{MISSING}", json={"title": "x"}).status_code == 404
    assert client.put(f"{URL}/{MISSING}/shortlist/{resume_id}").status_code == 404
