import pytest

from app.core.config import AppEnv, Settings, get_settings


def test_env_vars_override_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("APP_ENV", "staging")
    monkeypatch.setenv("LOG_LEVEL", "DEBUG")
    monkeypatch.setenv("MONGODB_DB", "other")
    s = Settings(_env_file=None)  # type: ignore[call-arg]
    assert s.app_env is AppEnv.STAGING
    assert s.log_level == "DEBUG"
    assert s.mongodb_db == "other"


def test_mongodb_uri_is_secret_and_hidden_from_repr(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MONGODB_URI", "mongodb+srv://user:hunter2@host")
    s = Settings(_env_file=None)  # type: ignore[call-arg]
    assert "hunter2" not in repr(s)
    assert s.mongodb_uri.get_secret_value() == "mongodb+srv://user:hunter2@host"


def test_unknown_env_keys_are_ignored(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MONGODB_USERNAME", "someone")
    Settings(_env_file=None)  # type: ignore[call-arg]  # must not raise


def test_invalid_env_value_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("APP_ENV", "prod-ish")
    with pytest.raises(ValueError, match="app_env"):
        Settings(_env_file=None)  # type: ignore[call-arg]


def test_get_settings_is_cached() -> None:
    assert get_settings() is get_settings()
