"""Application settings: the one place configuration is read.

Rule: configuration comes from environment variables only (a local `.env` file is
loaded for convenience). No config files, CLI flags or settings stored in the DB,
so every environment (mock / staging / production) is configured the same way.
"""

from enum import StrEnum
from functools import lru_cache

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class AppEnv(StrEnum):
    LOCAL = "local"
    MOCK = "mock"
    STAGING = "staging"
    PRODUCTION = "production"


class Settings(BaseSettings):
    """Typed view of the environment. Field names map to upper-case env vars."""

    # extra="ignore": .env also holds keys other tools use (e.g. MONGODB_USERNAME),
    # and an unknown key should never stop the app from starting.
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_name: str = "recruiter"
    app_version: str = "0.1.0"
    app_env: AppEnv = AppEnv.LOCAL
    log_level: str = "INFO"

    # SecretStr keeps the URI (it contains the password) out of logs and reprs.
    mongodb_uri: SecretStr = SecretStr("mongodb://localhost:27017/?directConnection=true")
    mongodb_db: str = "recruiter"


@lru_cache
def get_settings() -> Settings:
    """Read the environment once per process; tests clear the cache to re-read."""
    return Settings()
