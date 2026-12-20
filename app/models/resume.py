"""Resume shapes returned by the API.

Compatibility: within /api/v1 fields are only ever added, and new ones must be optional
(tests/compat enforces this). The stored document carries `schema_version`; the
repository upgrades old versions on read so this model only ever sees the current one.

v1: identity, skills, jobs, education.
v2: contact, certifications, projects, languages, raw section text, original file.
    (+ Phase 5: skill_ancestors, unmapped_skills, certification skills: additive with defaults.)
    (+ Phase 6: evidenced_skills, evidenced_ancestors, category_strength, titles: additive.)
    (+ Phase 9: job bullets, so the UI can show what was done in each job: additive.)
"""

from collections.abc import Iterable
from datetime import date, datetime

from pydantic import BaseModel, Field

CURRENT_SCHEMA_VERSION = 2


class Job(BaseModel):
    company: str
    title: str
    start: date | None = None
    end: date | None = None  # None = current job
    bullets: list[str] = Field([], description="What was done in this job, as written")


class TitleLevels(BaseModel):
    """Job titles by recency and the KB categories they name, kept apart so search can
    give the current job full title credit and older ones less (an ATS reads the current
    title first). Computed at tagging from `jobs`."""

    now: str | None = Field(None, description="Current or most recent job title")
    before: str | None = Field(None, description="The job before that")
    older: list[str] = []
    now_categories: list[str] = Field([], description='e.g. "Security Analyst" -> security')
    before_categories: list[str] = []
    older_categories: list[str] = []


def by_recency(jobs: Iterable[Job]) -> list[Job]:
    """Current jobs first, then by end and start date, latest first."""
    return sorted(
        jobs, key=lambda j: (j.end is None, j.end or date.min, j.start or date.min), reverse=True
    )


def title_levels(jobs: Iterable[Job], categories: dict[str, set[str]]) -> TitleLevels:
    """Titles by recency, with the categories each names (`categories` maps a title to
    them, from the KB)."""
    titles = [j.title for j in by_recency(jobs)]

    def cats(some: list[str]) -> list[str]:
        return sorted({c for t in some for c in categories.get(t, set())})

    return TitleLevels(
        now=titles[0] if titles else None,
        before=titles[1] if len(titles) > 1 else None,
        older=titles[2:],
        now_categories=cats(titles[:1]),
        before_categories=cats(titles[1:2]),
        older_categories=cats(titles[2:]),
    )


class Education(BaseModel):
    school: str
    degree: str | None = None
    field: str | None = None
    year: int | None = None


class Contact(BaseModel):
    """PII: returned to API callers, but never logged, embedded or sent to the LLM."""

    email: str | None = None
    phone: str | None = None
    links: list[str] = Field([], description="LinkedIn, GitHub, portfolio, ...")


class Certification(BaseModel):
    name: str
    issuer: str | None = None
    year: int | None = None
    skills: list[str] = Field([], description="Knowledge-base skill ids it covers")


class Project(BaseModel):
    name: str
    description: str | None = None
    skills: list[str] = []
    url: str | None = None


class SpokenLanguage(BaseModel):
    language: str
    level: str | None = Field(None, description="e.g. native, fluent, professional, basic")


class ResumeSections(BaseModel):
    """Raw text of each section as it appeared in the PDF. Used for search highlights."""

    summary: str | None = None
    experience: str | None = None
    education: str | None = None
    skills: str | None = None
    projects: str | None = None
    certifications: str | None = None
    languages: str | None = None
    other: str | None = Field(None, description="Text under headings we don't recognise")


class ResumeFile(BaseModel):
    filename: str
    size_bytes: int
    sha256: str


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
    # Added in Phase 5 with defaults, so stored v2 documents read as is (no version bump).
    skill_ancestors: list[str] = Field(
        [], description="Inherited from the knowledge base (AWS -> cloud): match, but rank lower"
    )
    unmapped_skills: list[str] = Field(
        [], description="Skills not in the knowledge base yet (queued for review)"
    )
    # Added in Phase 6. Like an ATS, a skill only counts when the work shows it (the user's
    # rule): listed skills that also appear in experience or projects.
    evidenced_skills: list[str] = Field(
        [], description="Skills that appear in work experience or projects, not only listed"
    )
    evidenced_ancestors: list[str] = Field(
        [], description="What the evidenced skills imply through the KB (aws -> cloud)"
    )
    category_strength: dict[str, int] = Field(
        {}, description="Evidenced skills per category: how strongly the resume fits it"
    )
    titles: TitleLevels = Field(
        TitleLevels(), description="Job titles by recency, for title fit in the match %"
    )
    jobs: list[Job] = []
    education: list[Education] = []
    # v2
    contact: Contact | None = None
    certifications: list[Certification] = []
    projects: list[Project] = []
    languages: list[SpokenLanguage] = []
    sections: ResumeSections | None = None
    file: ResumeFile | None = Field(None, description="Original PDF, if uploaded")


class Resume(NewResume):
    id: str = Field(description="Resume id (Mongo ObjectId as a 24-char hex string)")
    created_at: datetime
    updated_at: datetime


class ResumePage(BaseModel):
    items: list[Resume]
    next_cursor: str | None = Field(
        None, description="Pass as `cursor` to get the next page; null on the last page"
    )


class ResumeTags(BaseModel):
    """The knowledge-base fields of one resume, read and rewritten when the KB changes."""

    id: str
    skills: list[str]
    skill_ancestors: list[str] = []
    skill_categories: list[str] = []
    unmapped_skills: list[str] = []
    evidenced_skills: list[str] = []
    evidenced_ancestors: list[str] = []
    category_strength: dict[str, int] = {}
    titles: TitleLevels = TitleLevels()
    # Read to recompute evidence and titles; never written back.
    evidence: str = Field("", exclude=True)
    jobs: list[Job] = Field([], exclude=True)


def evidence_text(
    titles: Iterable[str], sections: ResumeSections | None, projects: Iterable[Project]
) -> str:
    """The text that shows work actually done: job titles, the experience and projects
    sections, and each project's name, description and skills."""
    parts = [*titles]
    if sections:
        parts += [sections.experience or "", sections.projects or ""]
    for p in projects:
        parts += [p.name, p.description or "", *p.skills]
    return "\n".join(part for part in parts if part)
