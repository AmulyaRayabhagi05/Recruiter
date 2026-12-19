from fastapi.testclient import TestClient


def test_health_reports_app_version_and_env(client: TestClient) -> None:
    res = client.get("/api/v1/health")
    assert res.status_code == 200
    assert res.json() == {"status": "ok", "app": "recruiter", "version": "0.1.0", "env": "mock"}
