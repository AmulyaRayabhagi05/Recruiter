import logging

import pytest
from fastapi import APIRouter, FastAPI
from fastapi.testclient import TestClient

from app.core.middleware import REQUEST_ID_HEADER


def test_incoming_request_id_is_echoed(client: TestClient) -> None:
    res = client.get("/api/v1/health", headers={REQUEST_ID_HEADER: "abc-123"})
    assert res.headers[REQUEST_ID_HEADER] == "abc-123"


def test_request_id_is_generated_when_missing(client: TestClient) -> None:
    res = client.get("/api/v1/health")
    assert len(res.headers[REQUEST_ID_HEADER]) == 32


@pytest.mark.parametrize("bad_id", ["x" * 65, "has\tcontrol"])
def test_oversized_or_unprintable_request_id_is_replaced(client: TestClient, bad_id: str) -> None:
    res = client.get("/api/v1/health", headers={REQUEST_ID_HEADER: bad_id})
    assert res.headers[REQUEST_ID_HEADER] != bad_id


def test_one_access_log_line_per_request(
    client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.INFO, logger="app.request"):
        client.get("/api/v1/health")
    lines = [r for r in caplog.records if r.name == "app.request"]
    assert len(lines) == 1
    rec = lines[0].__dict__
    assert rec["method"] == "GET"
    assert rec["route"] == "/api/v1/health"
    assert rec["status"] == 200
    assert rec["latency_ms"] >= 0


def test_route_is_the_template_not_the_raw_id(
    client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    app = client.app
    assert isinstance(app, FastAPI)
    router = APIRouter()

    @router.get("/resumes/{resume_id}")
    def get_resume(resume_id: str) -> dict[str, str]:
        return {"id": resume_id}

    app.include_router(router, prefix="/api/v1")
    with caplog.at_level(logging.INFO, logger="app.request"):
        client.get("/api/v1/resumes/abc123")
    rec = next(r for r in caplog.records if r.name == "app.request").__dict__
    assert rec["route"] == "/api/v1/resumes/{resume_id}"


def test_unmatched_route_logs_raw_path(
    client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.INFO, logger="app.request"):
        client.get("/nope/here")
    rec = next(r for r in caplog.records if r.name == "app.request").__dict__
    assert rec["route"] == "/nope/here"
    assert rec["status"] == 404
