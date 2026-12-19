import logging

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core.errors import (
    PROBLEM_JSON,
    AppError,
    InputValidationError,
    NotFoundError,
    PayloadTooLargeError,
    UnsupportedFileError,
    UpstreamError,
)


def _add_raising_route(app: FastAPI, exc: Exception) -> None:
    @app.get("/boom")
    def boom() -> None:
        raise exc


@pytest.mark.parametrize(
    ("exc", "status", "code"),
    [
        (NotFoundError("resume 42 not found"), 404, "not_found"),
        (InputValidationError("bad filter"), 422, "invalid_input"),
        (UnsupportedFileError("not a PDF"), 415, "unsupported_file"),
        (PayloadTooLargeError("over 10 MB"), 413, "payload_too_large"),
        (UpstreamError("LLM timed out"), 502, "upstream_error"),
    ],
)
def test_app_errors_become_problem_json(
    app: FastAPI, client: TestClient, exc: AppError, status: int, code: str
) -> None:
    _add_raising_route(app, exc)
    res = client.get("/boom", headers={"X-Request-ID": "req-1"})
    assert res.status_code == status
    assert res.headers["content-type"] == PROBLEM_JSON
    body = res.json()
    assert body["code"] == code
    assert body["status"] == status
    assert body["detail"] == exc.args[0]
    assert body["request_id"] == "req-1"


def test_5xx_app_error_is_logged_at_error(
    app: FastAPI, client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    _add_raising_route(app, UpstreamError("down"))
    with caplog.at_level(logging.INFO):
        client.get("/boom")
    rec = next(r for r in caplog.records if r.getMessage() == "app_error")
    assert rec.levelno == logging.ERROR


def test_4xx_app_error_is_logged_at_info(
    app: FastAPI, client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    _add_raising_route(app, NotFoundError("x"))
    with caplog.at_level(logging.INFO):
        client.get("/boom")
    rec = next(r for r in caplog.records if r.getMessage() == "app_error")
    assert rec.levelno == logging.INFO


def test_unexpected_error_hides_details_but_keeps_request_id(
    app: FastAPI, client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    _add_raising_route(app, RuntimeError("secret internals"))
    with caplog.at_level(logging.ERROR):
        res = client.get("/boom", headers={"X-Request-ID": "req-500"})
    assert res.status_code == 500
    body = res.json()
    assert body["code"] == "internal_error"
    assert "secret internals" not in res.text
    assert body["request_id"] == "req-500"
    assert any(r.getMessage() == "unhandled_error" and r.exc_info for r in caplog.records)


def test_request_validation_error_is_problem_json_without_input_echo(
    app: FastAPI, client: TestClient
) -> None:
    @app.get("/items")
    def items(limit: int) -> dict[str, int]:
        return {"limit": limit}

    res = client.get("/items", params={"limit": "john.doe@example.com"})
    assert res.status_code == 422
    body = res.json()
    assert body["code"] == "invalid_request"
    assert body["errors"][0]["loc"] == ["query", "limit"]
    assert "john.doe@example.com" not in res.text


def test_unknown_route_is_problem_json(client: TestClient) -> None:
    res = client.get("/api/v1/does-not-exist")
    assert res.status_code == 404
    assert res.headers["content-type"] == PROBLEM_JSON
    assert res.json()["code"] == "not_found"


def test_other_http_errors_use_generic_code(client: TestClient) -> None:
    res = client.post("/api/v1/health")  # GET-only route
    assert res.status_code == 405
    assert res.json()["code"] == "http_error"
