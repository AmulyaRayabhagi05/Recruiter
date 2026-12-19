"""Resume shapes returned by the API.

Compatibility: within /api/v1 fields are only ever added, and new ones must be optional
(tests/compat enforces this). The stored document carries `schema_version`; the
repository upgrades old versions on read so this model only ever sees the current one.
"""

from datetime import date, datetime

from pydantic import BaseModel, Field

CURRENT_SCHEMA_VERSION = 1


class Job(BaseModel):
    company: str
    title: str
    start: date | None = None
    end: date | None = None  # None = current job


class Education(BaseModel):
    school: str
    degree: str | None = None
    field: str | None = None
    year: int | None = None


class NewResume(BaseModel):
    """A resume before it is stored (no id or timestamps yet)."""

    external_id: str | None = Field(None, description="Caller's own reference, unique if set")
    name: str
    headline: str | None = None
    location: str | None = None
    years_experience: float | None = None
    summary: str | None = None
    skills: list[str] = []
    skill_categories: list[str] = []
    jobs: list[Job] = []
    education: list[Education] = []


class Resume(NewResume):
    id: str = Field(description="Resume id (Mongo ObjectId as a 24-char hex string)")
    created_at: datetime
    updated_at: datetime


class ResumePage(BaseModel):
    items: list[Resume]
    next_cursor: str | None = Field(
        None, description="Pass as `cursor` to get the next page; null on the last page"
    )
