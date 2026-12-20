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
from tests.fakes.fake_resume_repository import FakeResumeRepository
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
    assert body["understood"] == {"skills": ["aws"], "words": []}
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
