"""Shared fixtures. Every test gets a fresh Settings cache and a fresh app."""

from collections.abc import Iterator

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.adapters.hash_embedder import HashEmbedder
from app.api.dependencies import get_embedder, get_file_store, get_jd_reader
from app.core.config import get_settings
from app.main import create_app
from tests.fakes.fake_file_store import FakeFileStore


@pytest.fixture(autouse=True)
def _mock_env(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    # Tests always run as the "mock" environment, whatever the developer's .env says.
    monkeypatch.setenv("APP_ENV", "mock")
    # Env vars beat .env, so a developer's real providers (e.g. EXTRACTOR=groq) never
    # leak into tests: no network calls, no API quota used, deterministic results.
    monkeypatch.setenv("EXTRACTOR", "heuristic")
    monkeypatch.setenv("EMBEDDER", "hash")
    monkeypatch.setenv("FILE_STORE", "local")
    # No UI: a local `npm run build` would add its catch-all route and shadow routes the
    # tests add. test_web_router.py points WEB_DIR at a build of its own.
    monkeypatch.setenv("WEB_DIR", "no-web-build")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture
def files() -> FakeFileStore:
    return FakeFileStore()


@pytest.fixture
def app(files: FakeFileStore) -> FastAPI:
    # Unit tests don't run the lifespan, so nothing sets app.state.file_store.
    app = create_app()
    app.dependency_overrides[get_file_store] = lambda: files
    app.dependency_overrides[get_embedder] = lambda: HashEmbedder(8)
    app.dependency_overrides[get_jd_reader] = lambda: None  # the rules read descriptions
    return app


@pytest.fixture
def client(app: FastAPI) -> TestClient:
    # raise_server_exceptions=False so 500 handling is tested as a client sees it.
    return TestClient(app, raise_server_exceptions=False)
