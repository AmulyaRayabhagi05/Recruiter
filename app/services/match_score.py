"""Match %: an ATS-style fit score, explained in parts a recruiter can read.

Like an ATS scanning a resume against what was asked, each result is scored in parts:

| Part | Weight | Full marks when |
|---|---|---|
| skills | 40 | every asked skill is used in work experience or projects |
| title | 20 | the current job title fits (earlier jobs count less) |
| experience | 20 | years are in the asked range |
| keywords | 10 | every other asked word appears |
| certifications | 5 | an asked certification is held |
| requirements | 5 | company / location / language filters are met |

Only the parts a search asks about count; their weights are scaled back to 100. The user's
rule (2026-12-19): **a skill counts only when the work shows it**. A skill that is only
listed earns nothing and is reported as `listed`. Ranking stays with the search engine,
which uses the same evidence; this number explains it. Phase 10 (paste a job description)
fills the same `Asked` from the description.
"""

from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date
from typing import NamedTuple

from app.models.resume import Job
from app.models.search import MatchedTerm, MatchScore, MatchVia, SearchRow
from app.services.kb_graph import term_key

WEIGHTS = {
    "skills": 40,
    "title": 20,
    "experience": 20,
    "keywords": 10,
    "certifications": 5,
    "requirements": 5,
}
CREDIT = {
    MatchVia.SKILL: 1.0,
    MatchVia.PARENT: 0.75,  # asked for cloud, used aws at work
    MatchVia.CERTIFIED: 0.5,  # proven by a certificate, not seen in work
    MatchVia.TEXT: 0.5,  # the words appear, but not as a known skill
    MatchVia.LISTED: 0.0,  # only listed: no credit, like an ATS
}
RECENCY = (1.0, 0.7, 0.5)  # current job, the one before, anything older
CATEGORY_FULL = 3  # skills used at work in a category for full marks on it
OVER_MAX_YEARS = 0.8  # more experience than asked: a small step down, not a fail
WORK_SECTIONS = frozenset({"experience", "projects"})


class Concept(NamedTuple):
    """One skill or category the search asked for (term = its name for display)."""

    term: str
    skill: str | None = None  # KB id; None for a term the KB doesn't know yet
    category: bool = False


@dataclass(frozen=True)
class Asked:
    """Everything a search (or later a job description) asks of a resume."""

    concepts: list[Concept] = field(default_factory=list)
    words: list[str] = field(default_factory=list)  # other words: keywords and title words
    titles: list[str] = field(default_factory=list)  # exact title filters, lower-case
    min_years: float | None = None
    max_years: float | None = None
    certifications: bool = False
    requirements: bool = False

    @property
    def categories(self) -> list[str]:
        return [c.skill for c in self.concepts if c.category and c.skill]

    def asks_title(self) -> bool:
        return bool(self.titles or self.categories or self.words)

    def asks_anything(self) -> bool:
        years = self.min_years is not None or self.max_years is not None
        return (
            bool(self.concepts or self.asks_title() or years)
            or self.certifications
            or (self.requirements)
        )


def near(a: str, b: str) -> bool:
    """At most one edit apart, like the search's typo tolerance (pythn ~ python)."""
    if abs(len(a) - len(b)) > 1:
        return False
    if len(a) > len(b):
        a, b = b, a
    i = next((i for i, (x, y) in enumerate(zip(a, b, strict=False)) if x != y), len(a))
    # Same length: one substitution. Otherwise: one letter inserted into the shorter word.
    rest = a[i + 1 :] if len(a) == len(b) else a[i:]
    return rest == b[i + 1 :]


def found(word: str, words: set[str]) -> bool:
    return word in words or any(near(word, w) for w in words)


def all_found(term: str, words: set[str]) -> bool:
    return all(found(w, words) for w in term_key(term).split())


def hit_words(row: SearchRow, sections: frozenset[str] | None = None) -> set[str]:
    return {
        w
        for h in row.highlights
        if sections is None or h.section in sections
        for hit in h.hits
        for w in term_key(hit).split()
    }


def known_skill_via(skill: str, row: SearchRow) -> MatchVia | None:
    if skill in row.evidenced_skills:
        return MatchVia.SKILL
    if skill in row.evidenced_ancestors:
        return MatchVia.PARENT
    if skill in row.cert_skills:
        return MatchVia.CERTIFIED
    if skill in (*row.skills, *row.skill_ancestors, *row.skill_categories):
        return MatchVia.LISTED
    return None


def category_credit(category: str, row: SearchRow) -> tuple[MatchVia | None, float]:
    """A category is met in proportion to how many of its skills were used at work."""
    strength = row.category_strength.get(category, 0)
    if strength:
        return MatchVia.SKILL, min(1.0, strength / CATEGORY_FULL)
    return (MatchVia.LISTED, 0.0) if category in row.skill_categories else (None, 0.0)


def unknown_term_via(term: str, row: SearchRow, work: set[str]) -> MatchVia | None:
    if all_found(term, work):
        return MatchVia.SKILL  # seen in experience or projects: that is evidence
    return MatchVia.LISTED if term in row.unmapped_skills else None


def concept_credit(
    c: Concept, row: SearchRow, words: set[str], work: set[str]
) -> tuple[MatchVia | None, float]:
    if c.category and c.skill:
        return category_credit(c.skill, row)
    via = known_skill_via(c.skill, row) if c.skill else unknown_term_via(c.term, row, work)
    if via is None and all_found(c.term, words):
        via = MatchVia.TEXT
    return via, CREDIT[via] if via else 0.0


def by_recency(jobs: Iterable[Job]) -> list[Job]:
    """Current jobs first, then by end and start date, latest first."""
    return sorted(
        jobs, key=lambda j: (j.end is None, j.end or date.min, j.start or date.min), reverse=True
    )


def title_quality(title: str, asked: Asked, title_categories: dict[str, set[str]]) -> float:
    words = set(term_key(title).split())
    scores = [sum(found(w, words) for w in asked.words) / len(asked.words)] if asked.words else []
    if asked.titles:
        scores.append(1.0 if title.strip().lower() in asked.titles else 0.0)
    if asked.categories:
        fits = title_categories.get(title, set()) & set(asked.categories)
        scores.append(1.0 if fits else 0.0)
    return max(scores, default=0.0)


def title_fit(asked: Asked, jobs: list[Job], title_categories: dict[str, set[str]]) -> float:
    return max(
        (
            RECENCY[min(rank, len(RECENCY) - 1)] * title_quality(j.title, asked, title_categories)
            for rank, j in enumerate(by_recency(jobs))
        ),
        default=0.0,
    )


def experience_fit(years: float | None, low: float | None, high: float | None) -> float:
    if years is None:
        return 0.0
    if low and years < low:
        return years / low
    if high is not None and years > high:
        return OVER_MAX_YEARS
    return 1.0


class _Terms:
    """Matched and missing terms, collected while scoring."""

    def __init__(self) -> None:
        self.matched: list[MatchedTerm] = []
        self.missing: list[str] = []

    def add(self, term: str, via: MatchVia | None, skill: str | None = None) -> None:
        if via is None:
            self.missing.append(term)
        else:
            self.matched.append(MatchedTerm(term=term, via=via, skill=skill))

    def coverage(self) -> int:
        asked = len(self.matched) + len(self.missing)
        return round(100 * len(self.matched) / asked) if asked else 100


def term_parts(asked: Asked, row: SearchRow, terms: _Terms) -> dict[str, float]:
    """Skills and keywords parts (0-1), recording each term as matched or missing."""
    words, work = hit_words(row), hit_words(row, WORK_SECTIONS)
    parts: dict[str, float] = {}
    if asked.concepts:
        credits = []
        for c in asked.concepts:
            via, credit = concept_credit(c, row, words, work)
            terms.add(c.term, via, c.skill)
            credits.append(credit)
        parts["skills"] = sum(credits) / len(credits)
    if asked.words:
        hits = [found(w, words) for w in asked.words]
        for w, hit in zip(asked.words, hits, strict=True):
            terms.add(w, MatchVia.TEXT if hit else None)
        parts["keywords"] = sum(hits) / len(hits)
    return parts


def other_parts(
    asked: Asked, row: SearchRow, title_categories: dict[str, set[str]]
) -> dict[str, float]:
    """Title, experience and filter parts (0-1), only for what was asked."""
    parts: dict[str, float] = {}
    if asked.asks_title():
        parts["title"] = title_fit(asked, row.jobs, title_categories)
    if asked.min_years is not None or asked.max_years is not None:
        parts["experience"] = experience_fit(row.years_experience, asked.min_years, asked.max_years)
    if asked.certifications:
        parts["certifications"] = 1.0  # search only returns resumes holding one
    if asked.requirements:
        parts["requirements"] = 1.0  # likewise: exact filters are met by every result
    return parts


def match_score(
    asked: Asked, row: SearchRow, title_categories: dict[str, set[str]] | None = None
) -> MatchScore | None:
    """ATS-style fit of `row` to `asked`, 0-100 in parts. None when nothing was asked."""
    if not asked.asks_anything():
        return None
    terms = _Terms()
    parts = term_parts(asked, row, terms) | other_parts(asked, row, title_categories or {})
    weight = sum(WEIGHTS[p] for p in parts)
    total = round(100 * sum(WEIGHTS[p] * v for p, v in parts.items()) / weight)
    return MatchScore(
        total=total,
        coverage=terms.coverage(),
        matched=terms.matched,
        missing=terms.missing,
        **{p: round(100 * v) for p, v in parts.items()},
    )
