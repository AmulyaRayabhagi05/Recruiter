"""Search request and response shapes (keyword now; NLP in Phase 7 reuses them).

A result is a summary card (snippet view): who, top facts, why it matched. The full resume
is one call away at GET /resumes/{id}. Contact details are never part of a result.
"""

from datetime import datetime
from enum import StrEnum
from typing import Annotated, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.core.limits import (
    DEFAULT_PAGE_SIZE,
    MAX_CURSOR_LEN,
    MAX_FILTER_VALUE_LEN,
    MAX_FILTER_VALUES,
    MAX_PAGE_SIZE,
    MAX_QUERY_LEN,
    MAX_YEARS,
)
from app.models.resume import Job

Value = Annotated[str, Field(min_length=1, max_length=MAX_FILTER_VALUE_LEN)]
Values = Annotated[list[Value], Field(max_length=MAX_FILTER_VALUES)]
Years = Annotated[float | None, Field(ge=0, le=MAX_YEARS)]


class SortOrder(StrEnum):
    RELEVANCE = "relevance"  # best match first; newest first when there is no query
    NEWEST = "newest"
    EXPERIENCE = "experience"  # most years first


class SearchFilters(BaseModel):
    """Every filter narrows the results; values within one filter are alternatives
    except where noted. Text values match whole names in any case."""

    model_config = ConfigDict(extra="forbid")

    skills: Values = Field(
        [], description="Has all of these, stated or via the KB (aws counts for cloud)"
    )
    categories: Values = Field([], description="In any of these categories, e.g. cloud, data")
    companies: Values = Field([], description="Worked at any of these companies (exact name)")
    titles: Values = Field([], description="Held any of these job titles (exact title)")
    locations: Values = Field([], description="Lives in any of these locations (exact)")
    certifications: Values = Field(
        [], description="Has a certification for any of these skills, or with this exact name"
    )
    languages: Values = Field([], description="Speaks all of these languages")
    min_years: Years = None
    max_years: Years = None

    @model_validator(mode="after")
    def _years_in_order(self) -> Self:
        low, high = self.min_years, self.max_years
        if low is not None and high is not None and low > high:
            raise ValueError("min_years must not be above max_years")
        return self


class SearchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    q: str | None = Field(
        None,
        max_length=MAX_QUERY_LEN,
        description="Words, skills, companies or titles. Leave out to browse with filters",
    )
    filters: SearchFilters = SearchFilters()
    sort: SortOrder = SortOrder.RELEVANCE
    limit: int = Field(DEFAULT_PAGE_SIZE, ge=1, le=MAX_PAGE_SIZE)
    cursor: str | None = Field(
        None, max_length=MAX_CURSOR_LEN, description="`next_cursor` of the previous page"
    )


class MatchVia(StrEnum):
    SKILL = "skill"  # used in work experience or projects (full credit)
    PARENT = "parent"  # implied by a skill used in work (asked for cloud, used aws)
    CERTIFIED = "certified"  # proven by a certification, not seen in work
    LISTED = "listed"  # only in the skills list, no evidence in work: no credit, like an ATS
    TEXT = "text"  # only the words appear in the resume


class MatchedTerm(BaseModel):
    term: str
    via: MatchVia
    skill: str | None = Field(None, description="KB skill id, when the term is a known skill")


Part = Annotated[int | None, Field(ge=0, le=100)]


class MatchScore(BaseModel):
    """ATS-style fit. Each part is 0-100, or null when the search didn't ask about it;
    `total` weighs the asked parts (skills 40, title 20, experience 20, keywords 10,
    certifications 5, other requirements 5), re-weighted to 100."""

    total: int = Field(ge=0, le=100, description="Fit %, for people (ranking is separate)")
    coverage: int = Field(ge=0, le=100, description="Share of asked-for terms found at all")
    skills: Part = Field(None, description="Asked skills used in work (listed-only: no credit)")
    title: Part = Field(None, description="Job titles fit (current job counts most)")
    experience: Part = Field(None, description="Years against the asked range")
    keywords: Part = Field(None, description="Other asked words found in the resume")
    certifications: Part = None
    requirements: Part = Field(None, description="Company, location, language filters met")
    matched: list[MatchedTerm] = []
    missing: list[str] = []


class Highlight(BaseModel):
    section: str = Field(description="Where it matched: experience, skills, summary, ...")
    snippet: str
    hits: list[str] = Field([], description="The words that matched, as written")


class SearchHit(BaseModel):
    id: str
    external_id: str | None = None
    name: str
    headline: str | None = None
    location: str | None = None
    years_experience: float | None = None
    skills: list[str] = []
    skill_categories: list[str] = []
    updated_at: datetime
    match: MatchScore | None = Field(
        None, description="Null when browsing with filters only (nothing to score against)"
    )
    highlights: list[Highlight] = []


class FacetBucket(BaseModel):
    value: str
    count: int


class Facets(BaseModel):
    """Counts over all results (not just this page), for refining the search.
    Company, location and language values come back lower-cased."""

    categories: list[FacetBucket] = []
    skills: list[FacetBucket] = []
    locations: list[FacetBucket] = []
    companies: list[FacetBucket] = []
    certifications: list[FacetBucket] = []
    languages: list[FacetBucket] = []


class QueryUnderstanding(BaseModel):
    """How the query was read: known skills (via the KB) and the other words."""

    skills: list[str] = Field([], description="KB skill ids found in the query")
    words: list[str] = Field([], description="Other words, matched as text")


class SearchPage(BaseModel):
    items: list[SearchHit]
    next_cursor: str | None = None
    total: int | None = Field(None, description="All matching resumes. First page only")
    facets: Facets | None = Field(None, description="First page only")
    ranked_top: int | None = Field(
        None,
        description="Set when results are ordered by match %: they are the best this-many "
        "matches, highest % first. Narrow the search to see others",
    )
    understood: QueryUnderstanding


# --- internal: what the service asks the repository for ---


class SkillFilter(BaseModel):
    """One required skill: any of `ids` (and what they imply), or the raw `term` on resumes
    whose skill the KB doesn't know yet."""

    ids: list[str] = []
    term: str


class SearchPlan(BaseModel):
    text: str | None = None
    skills: list[str] = []  # KB ids from the query: rank direct > certification > parent
    rank_categories: list[str] = []  # categories named in the query: rank by fit, not filter
    required_skills: list[SkillFilter] = []
    categories: list[str] = []
    companies: list[str] = []
    titles: list[str] = []
    locations: list[str] = []
    languages: list[str] = []
    cert_skills: list[str] = []
    cert_names: list[str] = []
    min_years: float | None = None
    max_years: float | None = None
    sort: SortOrder = SortOrder.RELEVANCE


class SearchRow(BaseModel):
    """One stored resume as search returns it, before scoring."""

    id: str
    external_id: str | None = None
    name: str
    headline: str | None = None
    location: str | None = None
    years_experience: float | None = None
    skills: list[str] = []
    skill_ancestors: list[str] = []
    skill_categories: list[str] = []
    unmapped_skills: list[str] = []
    evidenced_skills: list[str] = []
    evidenced_ancestors: list[str] = []
    category_strength: dict[str, int] = {}
    cert_skills: list[str] = []
    jobs: list[Job] = []
    updated_at: datetime
    highlights: list[Highlight] = []
    token: str = Field(description="Search position, for the next page")
