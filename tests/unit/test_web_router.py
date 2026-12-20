from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.web_router import build_web_router
from app.core.config import get_settings
from app.core.errors import register_error_handlers
from app.main import create_app


@pytest.fixture
def built(tmp_path: Path) -> Path:
    """A stand-in for web/dist: index.html, one asset, and a secret beside the build."""
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<div id=root></div>", encoding="utf-8")
    (dist / "assets" / "app.js").write_text("console.log(1)", encoding="utf-8")
    (tmp_path / "secret.txt").write_text("nope", encoding="utf-8")
    return dist


@pytest.fixture
def web(built: Path) -> TestClient:
    app = FastAPI()
    register_error_handlers(app)
    app.include_router(build_web_router(built))
    return TestClient(app)


def test_root_serves_the_ui(web: TestClient) -> None:
    res = web.get("/")
    assert res.status_code == 200
    assert "id=root" in res.text


def test_built_files_are_served(web: TestClient) -> None:
    assert web.get("/assets/app.js").text == "console.log(1)"


def test_ui_routes_get_index_html(web: TestClient) -> None:
    # /resumes/<id> is a browser route: a reload must land on the app, not a 404.
    assert "id=root" in web.get("/resumes/abc").text


def test_unknown_api_paths_stay_problem_json_404s(web: TestClient) -> None:
    res = web.get("/api/v1/nope")
    assert res.status_code == 404
    assert res.json()["code"] == "not_found"


def test_paths_cannot_escape_the_build(web: TestClient) -> None:
    assert "nope" not in web.get("/../secret.txt").text
    assert "nope" not in web.get("/assets/%2e%2e/%2e%2e/secret.txt").text


def test_app_serves_ui_only_when_built(built: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("WEB_DIR", str(built))
    get_settings.cache_clear()
    try:
        with_ui = TestClient(create_app())
        monkeypatch.setenv("WEB_DIR", str(built / "missing"))
        get_settings.cache_clear()
        without = TestClient(create_app())
    finally:
        get_settings.cache_clear()
    assert "id=root" in with_ui.get("/resumes/abc").text
    assert without.get("/resumes/abc").status_code == 404
