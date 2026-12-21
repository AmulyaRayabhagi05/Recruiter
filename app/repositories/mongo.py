"""MongoDB connection: one client per process, created and closed by the app lifespan."""

import logging
from datetime import date, datetime
from typing import Any

from bson.codec_options import CodecOptions, TypeEncoder, TypeRegistry
from pymongo import AsyncMongoClient
from pymongo.asynchronous.database import AsyncDatabase
from pymongo.errors import PyMongoError

from app.core.config import Settings
from app.core.errors import UpstreamError
from app.core.limits import DB_SERVER_SELECTION_TIMEOUT_MS

logger = logging.getLogger(__name__)

Document = dict[str, Any]
RESUMES = "resumes"
INGEST_JOBS = "ingest_jobs"
SKILLS = "skills"
KB_CANDIDATES = "kb_candidates"
JOB_POSTINGS = "job_postings"
KB_SYNONYMS = "kb_synonyms"  # Atlas Search synonym source (used by keyword search)


class _DateEncoder(TypeEncoder):
    """BSON has no date-only type. Store `date` as midnight UTC `datetime`.

    Chosen over ISO strings so job dates stay sortable/range-queryable; pydantic turns a
    midnight datetime back into a `date` on read.
    """

    python_type = date

    def transform_python(self, value: date) -> datetime:
        return datetime(value.year, value.month, value.day)


CODEC_OPTIONS: CodecOptions[Document] = CodecOptions(
    tz_aware=True, type_registry=TypeRegistry([_DateEncoder()])
)


def create_client(settings: Settings) -> AsyncMongoClient[Document]:
    """Lazy: no network I/O until the first operation, so startup never blocks on Atlas."""
    return AsyncMongoClient(
        settings.mongodb_uri.get_secret_value(),
        serverSelectionTimeoutMS=DB_SERVER_SELECTION_TIMEOUT_MS,
        appname=settings.app_name,
    )


def get_database(client: AsyncMongoClient[Document], name: str) -> AsyncDatabase[Document]:
    return client.get_database(name, codec_options=CODEC_OPTIONS)


async def ping(db: AsyncDatabase[Document]) -> None:
    """Raises UpstreamError if the database can't be reached."""
    try:
        await db.command("ping")
    except PyMongoError as exc:
        raise UpstreamError("Database unreachable") from exc
