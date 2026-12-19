from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.dependencies import get_db_ping
from app.core.errors import UpstreamError


def test_health_reports_app_version_and_env(client: TestClient) -> None:
    res = client.get("/api/v1/health")
    assert res.status_code == 200
    assert res.json() == {"status": "ok", "app": "recruiter", "version": "0.1.0", "env": "mock"}


def test_ready_when_database_answers(app: FastAPI, client: TestClient) -> None:
    async def ok() -> None:
        return None

    app.dependency_overrides[get_db_ping] = lambda: ok
    res = client.get("/api/v1/health/ready")
    assert res.status_code == 200
    assert res.json() == {"status": "ready"}


def test_not_ready_when_database_is_down(app: FastAPI, client: TestClient) -> None:
    async def down() -> None:
        raise UpstreamError("Database unreachable")

    app.dependency_overrides[get_db_ping] = lambda: down
    res = client.get("/api/v1/health/ready")
    assert res.status_code == 502
    assert res.json()["code"] == "upstream_error"
