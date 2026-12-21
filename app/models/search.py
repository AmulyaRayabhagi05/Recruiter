"""Search request and response shapes, shared by keyword, NLP and similar-resume search.

A result is a summary card (snippet view): who, top facts, why it matched. The full resume
is one call away at GET /resumes/{id}. Contact details are never part of a result.
"""

from datetime import datetime
from enum import StrEnum
from typing import Annotated, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.core.limits import (
    DEFAULT_PAGE_SIZE,
    DEFAULT_SIMILAR,
    MAX_CURSOR_LEN,
    MAX_FILTER_VALUE_LEN,
    MAX_FILTER_VALUES,
    MAX_PAGE_SIZE,
    MAX_QUERY_LEN,
    MAX_YEARS,
)
from app.models.resume import Job, TitleLevels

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
    min_match: int | None = Field(
        None,
        ge=1,
        le=100,
        description="Only results scoring at least this match %. Needs relevance sort and "
        "a query or filters to score against",
    )


class SimilarRequest(BaseModel):
    """Resumes like one resume: same skills used at work, similar years and title, and
    close in meaning. The resume itself is never in the results."""

    model_config = ConfigDict(extra="forbid")

    filters: SearchFilters = SearchFilters()
    limit: int = Field(DEFAULT_SIMILAR, ge=1, le=MAX_PAGE_SIZE)
    cursor: str | None = Field(
        None, max_length=MAX_CURSOR_LEN, description="`next_cursor` of the previous page"
    )
    min_match: int | None = Field(
        None, ge=1, le=100, description="Only results scoring at least this match %"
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
    preferred: bool = Field(False, description="A nice-to-have of a job description")


Part = Annotated[int | None, Field(ge=0, le=100)]


class MatchScore(BaseModel):
    """ATS-style fit. Each part is 0-100, or null when the search didn't ask about it;
    `total` weighs the asked parts (skills 40, keywords 20, experience 20, title 10,
    certifications 5, other requirements 5, nice-to-haves 10), re-weighted to 100. NLP
    and similar-resume search add `meaning`, worth 15 of the 100 (the other parts share
    the remaining 85)."""

    total: int = Field(ge=0, le=100, description="Fit %. Relevance results are listed by it")
    coverage: int = Field(ge=0, le=100, description="Share of asked-for terms found at all")
    skills: Part = Field(None, description="Asked skills used in work (listed-only: no credit)")
    title: Part = Field(None, description="Job titles fit (current job counts most)")
    experience: Part = Field(None, description="Years against the asked range")
    keywords: Part = Field(None, description="Other asked words found in the resume")
    certifications: Part = None
    requirements: Part = Field(None, description="Company, location, language filters met")
    meaning: Part = Field(None, description="How close the resume is in meaning (NLP, similar)")
    preferred: Part = Field(None, description="Nice-to-have skills of a job description met")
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


class SuggestionKind(StrEnum):
    SKILL = "skill"
    TITLE = "title"
    LOCATION = "location"


class Suggestion(BaseModel):
    """A completion of the search box, from terms the resumes actually hold."""

    text: str = Field(description="The whole query with its last words completed")
    kind: SuggestionKind
    count: int = Field(description="Resumes with this term")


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
    """How the query was read: known skills (via the KB), the other words, and (NLP search)
    the phrases turned into filters or scoring."""

    skills: list[str] = Field([], description="KB skill ids found in the query")
    words: list[str] = Field([], description="Other words, matched as text")
    min_years: float | None = Field(None, description='From "5+ years", "at least 3 years"')
    max_years: float | None = Field(None, description='From "under 3 years", "2-4 years"')
    locations: list[str] = Field([], description='From "in Austin": a filter')
    certifications: list[str] = Field([], description='KB ids from "AWS certified": a filter')
    seniority: str | None = Field(
        None, description='"senior" etc.: scores years and titles, never hides anyone'
    )
    meaning: bool = Field(False, description="Results are also scored by meaning")


class SearchPage(BaseModel):
    items: list[SearchHit]
    next_cursor: str | None = None
    total: int | None = Field(None, description="All matching resumes. First page only")
    facets: Facets | None = Field(None, description="First page only")
    understood: QueryUnderstanding


# --- internal: what the service asks the repository for ---


class SkillFilter(BaseModel):
    """One required skill: any of `ids` (and what they imply), or the raw `term` on resumes
    whose skill the KB doesn't know yet."""

    ids: list[str] = []
    term: str


class TestKind(StrEnum):
    HAS = "has"  # a tag field holds `value`
    STRENGTH = "strength"  # category_strength[value] is within low..high
    TEXT = "text"  # every word of `value` appears in the `where` text (synonyms, one typo)
    EXACT_TITLE = "exact_title"  # the `where` title is exactly `value` (any case)
    YEARS = "years"  # years_experience is within low..high
    AMONG = "among"  # the resume is one of `values` (ids), e.g. the ones closest in meaning
    ALWAYS = "always"


class TextWhere(StrEnum):
    ANYWHERE = "anywhere"
    WORK = "work"  # experience and projects sections
    TITLE_NOW = "now"
    TITLE_BEFORE = "before"
    TITLE_OLDER = "older"


class ScoreTest(BaseModel):
    """One yes/no question about a resume. The search engine answers it to rank; the
    service answers the same question to explain the score, so the two cannot disagree."""

    model_config = ConfigDict(frozen=True)

    kind: TestKind
    field: str = ""  # HAS: a SearchRow tag field, e.g. evidenced_skills, titles.now_categories
    value: str = ""
    where: TextWhere = TextWhere.ANYWHERE
    low: float = 0
    high: float | None = None
    values: tuple[str, ...] = ()

    @property
    def key(self) -> str:
        return f"{self.kind}:{self.field}:{self.where}:{self.value}:{self.low}:{self.high}"


class ScoreClause(BaseModel):
    """`points` of the match % when every `must` test holds and no `must_not` one does.
    Clauses for one asked item exclude each other, so an item scores its best way only."""

    part: str
    item: int  # index of the asked item it credits
    via: MatchVia | None = None
    points: float
    must: list[ScoreTest]
    must_not: list[ScoreTest] = []


class TextHits(BaseModel):
    """What the engine found in one resume's text: which text tests held (their keys),
    and where the asked words appear."""

    keys: set[str] = set()
    highlights: list[Highlight] = []


class SearchPlan(BaseModel):
    text: str | None = None
    skills: list[str] = []  # KB ids from the query: a resume with one matches the query
    scoring: list[ScoreClause] = []  # the match %, which relevance sorts by
    required_skills: list[SkillFilter] = []
    categories: list[str] = []
    companies: list[str] = []
    titles: list[str] = []
    locations: list[str] = []
    places: list[str] = []  # location words read from the query ("in austin"): a filter
    languages: list[str] = []
    cert_skills: list[str] = []
    cert_names: list[str] = []
    min_years: float | None = None
    max_years: float | None = None
    exclude_ids: list[str] = []  # similar resumes: never the resume itself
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
    titles: TitleLevels = TitleLevels()
    updated_at: datetime
    highlights: list[Highlight] = []
    token: str = Field(description="Search position, for the next page")
    score: float | None = None  # the engine's score: the match % when sorting by relevance
