import asyncio

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.dependencies import (
    get_kb_candidate_repository,
    get_resume_repository,
    get_search_repository,
    get_skill_repository,
)
from app.core.errors import UpstreamError
from app.core.limits import MAX_FILTER_VALUES, MAX_QUERY_LEN
from app.models.resume import Job, TitleLevels
from app.models.search import Facets, SearchPlan, SearchRow
from tests.fakes.fake_resume_repository import FakeResumeRepository, new_resume
from tests.fakes.fake_search_repository import FakeSearchRepository, highlight, row
from tests.fakes.fake_skill_repository import FakeKbCandidateRepository, FakeSkillRepository

URL = "/api/v1/search/keyword"


@pytest.fixture(autouse=True)
def kb(app: FastAPI) -> None:
    # Factories, not the classes: FastAPI would read constructor arguments as parameters.
    app.dependency_overrides[get_skill_repository] = lambda: FakeSkillRepository()
    app.dependency_overrides[get_kb_candidate_repository] = lambda: FakeKbCandidateRepository()
    app.dependency_overrides[get_resume_repository] = lambda: FakeResumeRepository()


@pytest.fixture
def repo(app: FastAPI) -> FakeSearchRepository:
    cloud_engineer = row(
        1,
        skills=["aws"],
        evidenced_skills=["aws"],
        category_strength={"cloud": 3},
        jobs=[Job(company="Acme", title="Cloud Engineer")],
        titles=TitleLevels(now="Cloud Engineer", now_categories=["cloud"]),
        highlights=[highlight("experience", "AWS")],
    )
    fake = FakeSearchRepository([cloud_engineer, row(2)])
    app.dependency_overrides[get_search_repository] = lambda: fake
    return fake


@pytest.mark.usefixtures("repo")
def test_keyword_search_returns_cards_with_match_and_counts(client: TestClient) -> None:
    res = client.post(URL, json={"q": "aws", "filters": {"categories": ["cloud"]}, "limit": 1})
    assert res.status_code == 200
    body = res.json()
    understood = body["understood"]
    assert (understood["skills"], understood["words"], understood["meaning"]) == (
        ["aws"],
        [],
        False,
    )
    first = body["items"][0]
    # aws used at work, strong in cloud, and the current title is a cloud job.
    match = first["match"]
    assert (match["total"], match["skills"], match["title"]) == (100, 100, 100)
    assert first["highlights"][0]["section"] == "experience"
    assert "contact" not in first and "token" not in first
    assert body["next_cursor"] == "tok1" and body["total"] == 2
    assert body["facets"]["categories"] == [{"value": "cloud", "count": 2}]


@pytest.mark.usefixtures("repo")
@pytest.mark.parametrize(
    "body",
    [
        {"q": "x" * (MAX_QUERY_LEN + 1)},
        {"limit": 0},
        {"limit": 101},
        {"sort": "random"},
        {"unknown": 1},
        {"filters": {"skills": ["a"] * (MAX_FILTER_VALUES + 1)}},
        {"filters": {"companies": [""]}},
        {"filters": {"min_years": 10, "max_years": 2}},
        {"filters": {"min_years": -1}},
        {"filters": {"colour": ["blue"]}},
        {"q": "aws", "min_match": 0},
        {"q": "aws", "min_match": 101},
        {"min_match": 50},  # nothing to score against
        {"q": "aws", "min_match": 50, "sort": "newest"},
    ],
)
def test_bad_requests_are_rejected(client: TestClient, body: dict[str, object]) -> None:
    res = client.post(URL, json=body)
    assert res.status_code == 422
    assert res.headers["content-type"].startswith("application/problem+json")


def test_search_engine_down_is_a_502(client: TestClient, app: FastAPI) -> None:
    class Down(FakeSearchRepository):
        async def search(self, plan: SearchPlan, limit: int, after: str | None) -> list[SearchRow]:
            raise UpstreamError("Search is unavailable right now")

        async def facets(self, plan: SearchPlan) -> tuple[int, Facets]:
            return 0, Facets()

    app.dependency_overrides[get_search_repository] = lambda: Down()
    res = client.post(URL, json={"q": "aws"})
    assert res.status_code == 502 and res.json()["code"] == "upstream_error"


@pytest.mark.usefixtures("repo")
def test_nlp_search_says_how_the_query_was_read(client: TestClient) -> None:
    res = client.post("/api/v1/search/nlp", json={"q": "senior aws engineer, 3+ years"})
    assert res.status_code == 200
    understood = res.json()["understood"]
    assert (understood["min_years"], understood["seniority"]) == (3, "senior")
    assert understood["skills"] == ["aws"] and understood["meaning"] is True


def test_similar_resumes_route(client: TestClient, app: FastAPI) -> None:
    resumes = FakeResumeRepository()
    [rid] = asyncio.run(resumes.insert_many([new_resume(evidenced_skills=["aws"])]))
    app.dependency_overrides[get_resume_repository] = lambda: resumes
    app.dependency_overrides[get_search_repository] = lambda: FakeSearchRepository([row(9)])
    res = client.post(f"/api/v1/resumes/{rid}/similar")  # no body: 5 by default
    assert res.status_code == 200 and [h["name"] for h in res.json()["items"]] == ["Person 9"]
    filtered = client.post(f"/api/v1/resumes/{rid}/similar", json={"filters": {"min_years": 2}})
    assert filtered.status_code == 200
    assert client.post(f"/api/v1/resumes/{'f' * 24}/similar").status_code == 404
    assert client.post("/api/v1/resumes/not-an-id/similar").status_code == 422
    assert client.post(f"/api/v1/resumes/{rid}/similar", json={"limit": 0}).status_code == 422


def test_suggest_route_completes_from_the_resumes(
    client: TestClient, repo: FakeSearchRepository
) -> None:
    res = client.get("/api/v1/search/suggest", params={"q": "cloud eng"})
    assert res.status_code == 200
    assert res.json() == [{"text": "cloud engineer", "kind": "title", "count": 1}]
    assert client.get("/api/v1/search/suggest").json() == []
    assert (
        client.get("/api/v1/search/suggest", params={"q": "x" * (MAX_QUERY_LEN + 1)}).status_code
        == 422
    )
