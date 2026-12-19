"""Shared fixtures. Every test gets a fresh Settings cache and a fresh app."""

from collections.abc import Iterator

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core.config import get_settings
from app.main import create_app


@pytest.fixture(autouse=True)
def _mock_env(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    # Tests always run as the "mock" environment, whatever the developer's .env says.
    monkeypatch.setenv("APP_ENV", "mock")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture
def app() -> FastAPI:
    return create_app()


@pytest.fixture
def client(app: FastAPI) -> TestClient:
    # raise_server_exceptions=False so 500 handling is tested as a client sees it.
    return TestClient(app, raise_server_exceptions=False)
