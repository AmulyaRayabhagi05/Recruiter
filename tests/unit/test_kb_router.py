import asyncio

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.dependencies import (
    get_kb_candidate_repository,
    get_resume_repository,
    get_skill_repository,
)
from app.core.config import get_settings
from app.models.skill import Proposal
from tests.fakes.fake_resume_repository import FakeResumeRepository
from tests.fakes.fake_skill_repository import FakeKbCandidateRepository, FakeSkillRepository


@pytest.fixture
def candidates(app: FastAPI) -> FakeKbCandidateRepository:
    fake = FakeKbCandidateRepository()
    skills, resumes = FakeSkillRepository(), FakeResumeRepository()
    app.dependency_overrides[get_kb_candidate_repository] = lambda: fake
    app.dependency_overrides[get_skill_repository] = lambda: skills
    app.dependency_overrides[get_resume_repository] = lambda: resumes
    asyncio.run(fake.record(["supabase", "teamwork"]))
    asyncio.run(
        fake.set_proposal(
            "supabase",
            Proposal(is_skill=True, name="Supabase", parents=["database"], confidence=0.7),
        )
    )
    return fake


@pytest.mark.usefixtures("candidates")
def test_resolve_and_get_skill(client: TestClient) -> None:
    res = client.get("/api/v1/kb/resolve", params={"term": "K8s"})
    assert res.status_code == 200
    assert res.json()["id"] == "kubernetes" and res.json()["categories"] == ["devops", "cloud"]
    assert client.get("/api/v1/kb/skills/aws").json()["name"] == "AWS"
    assert client.get("/api/v1/kb/skills/nope").status_code == 404
    assert client.get("/api/v1/kb/skills/Bad_Id").status_code == 422
    assert client.get("/api/v1/kb/resolve", params={"term": "zzz"}).status_code == 404


@pytest.mark.usefixtures("candidates")
def test_review_queue_lists_pending_by_default(client: TestClient) -> None:
    pending = client.get("/api/v1/kb/candidates").json()
    assert [c["term"] for c in pending] == ["supabase"]
    assert pending[0]["proposal"]["parents"] == ["database"]
    new = client.get("/api/v1/kb/candidates", params={"status": "new"}).json()
    assert [c["term"] for c in new] == ["teamwork"]
    assert client.get("/api/v1/kb/candidates", params={"limit": 101}).status_code == 422


@pytest.mark.usefixtures("candidates")
def test_accept_with_no_body_uses_proposal(client: TestClient) -> None:
    res = client.post("/api/v1/kb/candidates/supabase/accept")
    assert res.status_code == 200
    assert res.json()["id"] == "supabase" and res.json()["source"] == "reviewed"
    again = client.post("/api/v1/kb/candidates/supabase/accept")
    assert again.status_code == 409


@pytest.mark.usefixtures("candidates")
def test_accept_with_overrides_and_reject(client: TestClient) -> None:
    body = {"name": "Teamwork.com", "parents": ["project-management"]}
    assert client.post("/api/v1/kb/candidates/teamwork/accept", json=body).json()["parents"] == [
        "project-management"
    ]
    assert client.post("/api/v1/kb/candidates/ghost/reject").status_code == 404
    bad = client.post("/api/v1/kb/candidates/x/accept", json={"parents": []})
    assert bad.status_code == 422


@pytest.mark.usefixtures("candidates")
def test_review_actions_need_the_api_key(
    monkeypatch: pytest.MonkeyPatch, client: TestClient
) -> None:
    monkeypatch.setenv("API_KEY", "s3cret")
    get_settings.cache_clear()
    assert client.post("/api/v1/kb/candidates/supabase/reject").status_code == 401
    ok = client.post("/api/v1/kb/candidates/supabase/reject", headers={"X-API-Key": "s3cret"})
    assert ok.status_code == 200 and ok.json()["status"] == "rejected"
    assert client.get("/api/v1/kb/candidates").status_code == 200  # reading stays open
