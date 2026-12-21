"""Job postings: a pasted job description, the requirements read from it, and the
shortlist of candidates picked for it. ("Posting" in code because "job" already means an
ingest job here; the UI and URLs say "jobs".)"""

from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

from app.core.limits import (
    DEFAULT_PAGE_SIZE,
    MAX_CURSOR_LEN,
    MAX_FILTER_VALUE_LEN,
    MAX_FILTER_VALUES,
    MAX_JD_CHARS,
    MAX_NOTE_LEN,
    MAX_PAGE_SIZE,
    MAX_POSTING_TITLE_LEN,
    MAX_YEARS,
)

Term = Annotated[str, Field(min_length=1, max_length=MAX_FILTER_VALUE_LEN)]
Terms = Annotated[list[Term], Field(max_length=MAX_FILTER_VALUES)]
Years = Annotated[float | None, Field(ge=0, le=MAX_YEARS)]
Title = Annotated[str, Field(min_length=1, max_length=MAX_POSTING_TITLE_LEN)]


class Requirements(BaseModel):
    """What a job asks for, as read from its description and edited by the recruiter.
    Skills are KB ids when the knowledge base knows them, else the words as written."""

    model_config = ConfigDict(extra="forbid")

    title: str | None = Field(None, max_length=MAX_POSTING_TITLE_LEN, description="Role title")
    min_years: Years = None
    max_years: Years = None
    skills: Terms = Field([], description="Required: score fully and show as missing")
    nice_to_have: Terms = Field([], description="Preferred: a smaller bonus, never missing")
    locations: Terms = Field([], description="Where the person must be (a filter)")
    certifications: Terms = Field([], description="Required certificates (KB ids or names)")


class ReadRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str = Field(min_length=1, max_length=MAX_JD_CHARS, description="The job description")


class ReadResult(BaseModel):
    requirements: Requirements
    read_by: str = Field(description='"rules" or the LLM model that read it')


class MatchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    requirements: Requirements
    limit: int = Field(DEFAULT_PAGE_SIZE, ge=1, le=MAX_PAGE_SIZE)
    cursor: str | None = Field(None, max_length=MAX_CURSOR_LEN)
    min_match: int | None = Field(None, ge=1, le=100)


class NewPosting(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: Title
    text: str = Field("", max_length=MAX_JD_CHARS)
    requirements: Requirements = Requirements()


class PostingUpdate(BaseModel):
    """Fields left out keep their value."""

    model_config = ConfigDict(extra="forbid")

    title: Title | None = None
    text: str | None = Field(None, max_length=MAX_JD_CHARS)
    requirements: Requirements | None = None


class ShortlistNote(BaseModel):
    model_config = ConfigDict(extra="forbid")

    note: str = Field("", max_length=MAX_NOTE_LEN)


class ShortlistEntry(BaseModel):
    resume_id: str
    note: str = ""
    added_at: datetime
    # Filled from the resume when read, so the list shows who it is without more calls.
    name: str | None = None
    headline: str | None = None


class Posting(NewPosting):
    id: str
    shortlist: list[ShortlistEntry] = []
    created_at: datetime
    updated_at: datetime


class PostingSummary(BaseModel):
    id: str
    title: str
    shortlisted: int
    updated_at: datetime


class PostingPage(BaseModel):
    items: list[PostingSummary]
    next_cursor: str | None = None
