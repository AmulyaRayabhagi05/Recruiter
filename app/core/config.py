"""Application settings: the one place configuration is read.

Rule: configuration comes from environment variables only (a local `.env` file is
loaded for convenience). No config files, CLI flags or settings stored in the DB,
so every environment (mock / staging / production) is configured the same way.

Defaults are the offline, free choices (local disk, heuristic extractor, hash
embedder) so `local` and `mock` need no accounts. Staging/production switch each
outside service on explicitly, and are refused at startup if half-configured.
"""

from enum import StrEnum
from functools import lru_cache
from typing import Self

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class AppEnv(StrEnum):
    LOCAL = "local"
    MOCK = "mock"
    STAGING = "staging"
    PRODUCTION = "production"


class FileStoreKind(StrEnum):
    LOCAL = "local"
    R2 = "r2"


class ExtractorKind(StrEnum):
    HEURISTIC = "heuristic"  # offline, rule-based; for local/mock and as a fallback
    GROQ = "groq"


class EmbedderKind(StrEnum):
    HASH = "hash"  # deterministic fake vectors; for local/mock tests
    FASTEMBED = "fastembed"


class Settings(BaseSettings):
    """Typed view of the environment. Field names map to upper-case env vars."""

    # extra="ignore": .env also holds keys other tools use (e.g. MONGODB_USERNAME),
    # and an unknown key should never stop the app from starting.
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_name: str = "recruiter"
    app_version: str = "0.1.0"
    app_env: AppEnv = AppEnv.LOCAL
    log_level: str = "INFO"

    # Required as X-API-Key on write routes when set. Mandatory in staging/production.
    api_key: SecretStr | None = None

    # SecretStr keeps the URI (it contains the password) out of logs and reprs.
    mongodb_uri: SecretStr = SecretStr("mongodb://localhost:27017/?directConnection=true")
    mongodb_db: str = "recruiter"

    file_store: FileStoreKind = FileStoreKind.LOCAL
    file_store_dir: str = "data/local/files"
    r2_endpoint_url: str | None = None  # https://<account-id>.r2.cloudflarestorage.com
    r2_bucket: str | None = None
    r2_access_key_id: SecretStr | None = None
    r2_secret_access_key: SecretStr | None = None

    extractor: ExtractorKind = ExtractorKind.HEURISTIC
    groq_api_key: SecretStr | None = None
    # gpt-oss-20b: a Groq production model, fast and cheap. (llama-3.1-8b-instant was retired.)
    groq_model: str = "openai/gpt-oss-20b"
    llm_min_interval_seconds: float = 2.0  # paces calls under the free-tier rate limit

    embedder: EmbedderKind = EmbedderKind.HASH
    embedding_model: str = "BAAI/bge-small-en-v1.5"
    embedding_dim: int = 384
    # CPU threads for the embedding model. Measured (bge-small, 16-core laptop): a query
    # takes ~15 ms on 4 threads, ~33 ms on 2, ~64 ms on all 16 (they get in each other's way).
    embed_threads: int = Field(4, ge=1)

    worker_enabled: bool = True

    # The built UI (Phase 9). Served at / when the folder holds index.html; the API runs
    # without it (tests, or before `npm run build`).
    web_dir: str = "web/dist"

    @model_validator(mode="after")
    def _outside_services_fully_configured(self) -> Self:
        missing = []
        if self.file_store is FileStoreKind.R2:
            r2 = {
                "R2_ENDPOINT_URL": self.r2_endpoint_url,
                "R2_BUCKET": self.r2_bucket,
                "R2_ACCESS_KEY_ID": self.r2_access_key_id,
                "R2_SECRET_ACCESS_KEY": self.r2_secret_access_key,
            }
            missing += [k for k, v in r2.items() if not v]
        if self.extractor is ExtractorKind.GROQ and not self.groq_api_key:
            missing.append("GROQ_API_KEY")
        if self.app_env in (AppEnv.STAGING, AppEnv.PRODUCTION) and not self.api_key:
            missing.append("API_KEY")
        if missing:
            raise ValueError(f"missing settings for {self.app_env.value}: {', '.join(missing)}")
        return self


@lru_cache
def get_settings() -> Settings:
    """Read the environment once per process; tests clear the cache to re-read."""
    return Settings()
