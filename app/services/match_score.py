"""Match %: an ATS-style fit score, explained in parts a recruiter can read.

Like an ATS scanning a resume against what was asked, each result is scored in parts:

| Part | Weight | Full marks when |
|---|---|---|
| skills | 40 | every asked skill is used in work experience or projects |
| title | 20 | every asked title word / title / category is in the current job title |
| experience | 20 | years are in the asked range |
| keywords | 10 | every other asked word appears |
| certifications | 5 | an asked certification is held |
| requirements | 5 | company / location / language filters are met |

Only the parts a search asks about count; their weights are scaled back to 100. The user's
rule (2026-12-19): **a skill counts only when the work shows it**. A skill that is only
listed earns nothing and is reported as `listed`.

One definition, two readers. `score_clauses` turns what was asked into yes/no clauses worth
points that add up to the %. The search engine sums the points of the clauses each resume
meets, so relevance order *is* match % order on every page. `explain` answers the same
clauses for the results shown, to give the parts and the matched / missing terms. Phase 10
(paste a job description) fills the same `Asked` from the description.
"""

from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import NamedTuple

from app.models.search import (
    MatchedTerm,
    MatchScore,
    MatchVia,
    ScoreClause,
    ScoreTest,
    SearchRow,
    TestKind,
    TextWhere,
)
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
}
# A title item counts fully in the current job title, less in older ones.
RECENCY = (
    (TextWhere.TITLE_NOW, 1.0),
    (TextWhere.TITLE_BEFORE, 0.7),
    (TextWhere.TITLE_OLDER, 0.5),
)
CATEGORY_FULL = 3  # skills used at work in a category for full marks on it
LISTED_FIELDS = ("skills", "skill_ancestors", "skill_categories")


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

    def title_items(self) -> list[tuple[TestKind, str]]:
        """Asked words, exact titles and categories, each judged against job titles."""
        return [
            *((TestKind.TEXT, w) for w in self.words),
            *((TestKind.EXACT_TITLE, t) for t in self.titles),
            *((TestKind.HAS, c) for c in self.categories),
        ]

    def asks_years(self) -> bool:
        return self.min_years is not None or self.max_years is not None

    def parts(self) -> list[str]:
        asks = {
            "skills": bool(self.concepts),
            "title": bool(self.title_items()),
            "experience": self.asks_years(),
            "keywords": bool(self.words),
            "certifications": self.certifications,
            "requirements": self.requirements,
        }
        return [part for part, yes in asks.items() if yes]

    def asks_anything(self) -> bool:
        return bool(self.parts())

    def items(self) -> list[tuple[str, str | None]]:
        """(display term, KB id) of the items clauses credit: concepts, then words."""
        return [(c.term, c.skill) for c in self.concepts] + [(w, None) for w in self.words]


def has(field_name: str, value: str) -> ScoreTest:
    return ScoreTest(kind=TestKind.HAS, field=field_name, value=value)


def text(value: str, where: TextWhere = TextWhere.ANYWHERE) -> ScoreTest:
    """Every word of `value` in the `where` text (the engine matches words, any case)."""
    return ScoreTest(kind=TestKind.TEXT, value=term_key(value), where=where)


def strength(category: str, low: int, high: int | None) -> ScoreTest:
    return ScoreTest(kind=TestKind.STRENGTH, value=category, low=low, high=high)


ALWAYS = ScoreTest(kind=TestKind.ALWAYS)


def skill_ways(c: Concept) -> list[tuple[MatchVia, float, ScoreTest]]:
    """How an asked skill can be met, best first: (via, credit, test)."""
    if c.category and c.skill:  # min(1, skills used at work in it / 3); ranges don't overlap
        return [
            (MatchVia.SKILL, 1.0, strength(c.skill, CATEGORY_FULL, None)),
            *(
                (MatchVia.SKILL, n / CATEGORY_FULL, strength(c.skill, n, n))
                for n in range(CATEGORY_FULL - 1, 0, -1)
            ),
        ]
    if c.skill is None:  # unknown to the KB: used when work mentions it
        return [(MatchVia.SKILL, 1.0, text(c.term, TextWhere.WORK))]
    return [
        (MatchVia.SKILL, 1.0, has("evidenced_skills", c.skill)),
        (MatchVia.PARENT, CREDIT[MatchVia.PARENT], has("evidenced_ancestors", c.skill)),
        (MatchVia.CERTIFIED, CREDIT[MatchVia.CERTIFIED], has("cert_skills", c.skill)),
    ]


def listed_tests(c: Concept) -> list[ScoreTest]:
    """Listed but not shown: no credit, and the words appearing don't earn text credit."""
    if c.category and c.skill:
        return [has("skill_categories", c.skill)]
    if c.skill is None:
        return [has("unmapped_skills", c.term)]
    return [has(f, c.skill) for f in LISTED_FIELDS]


def _clause(
    part: str,
    item: int,
    via: MatchVia | None,
    points: float,
    must: ScoreTest,
    unless: list[ScoreTest],
) -> ScoreClause:
    return ScoreClause(part=part, item=item, via=via, points=points, must=[must], must_not=unless)


def concept_clauses(c: Concept, item: int, share: float) -> list[ScoreClause]:
    """Each way to meet an asked skill, excluding the better ways, so it scores once."""
    clauses: list[ScoreClause] = []
    better: list[ScoreTest] = []
    for via, credit, test in skill_ways(c):
        clauses.append(
            _clause("skills", item, via, share * credit, test, [] if c.category else better)
        )
        better = [*better, test]
    if not c.category:  # the words appear, but not as a used, implied or certified skill
        unless = [*better, *listed_tests(c)]
        points = share * CREDIT[MatchVia.TEXT]
        clauses.append(_clause("skills", item, MatchVia.TEXT, points, text(c.term), unless))
    return clauses


def title_clauses(kind: TestKind, value: str, share: float) -> list[ScoreClause]:
    """One title item, credited by the most recent job whose title meets it."""
    clauses: list[ScoreClause] = []
    newer: list[ScoreTest] = []
    for where, recency in RECENCY:
        if kind is TestKind.HAS:
            test = has(f"titles.{where}_categories", value)
        else:
            test = ScoreTest(kind=kind, value=value, where=where)
        clauses.append(_clause("title", -1, None, share * recency, test, newer))
        newer = [*newer, test]
    return clauses


def score_clauses(asked: Asked) -> list[ScoreClause]:
    """The match % as clauses: a resume's % is the sum of points of the clauses it meets.

    Experience, certifications and the other requirements are search filters, so every
    result meets them (the years filter only returns resumes in range): they add a
    constant."""
    parts = asked.parts()
    if not parts:
        return []
    scale = 100 / sum(WEIGHTS[p] for p in parts)

    def share(part: str, count: int) -> float:
        return WEIGHTS[part] * scale / count

    clauses: list[ScoreClause] = []
    for i, c in enumerate(asked.concepts):
        clauses += concept_clauses(c, i, share("skills", len(asked.concepts)))
    for i, w in enumerate(asked.words, start=len(asked.concepts)):
        points = share("keywords", len(asked.words))
        clauses.append(_clause("keywords", i, MatchVia.TEXT, points, text(w), []))
    items = asked.title_items()
    for kind, value in items:
        clauses += title_clauses(kind, value, share("title", len(items)))
    for part in ("experience", "certifications", "requirements"):
        if part in parts:
            clauses.append(_clause(part, -1, None, share(part, 1), ALWAYS, []))
    return clauses


# --- explaining: the same clauses, answered for one resume ---


def text_tests(clauses: Iterable[ScoreClause]) -> list[ScoreTest]:
    """Tests only the search engine can answer (words in text, with synonyms and typos)."""
    found = {t.key: t for c in clauses for t in [*c.must, *c.must_not] if t.kind is TestKind.TEXT}
    return list(found.values())


def titles_at(row: SearchRow, where: TextWhere) -> list[str]:
    t = row.titles
    if where is TextWhere.TITLE_NOW:
        return [t.now] if t.now else []
    if where is TextWhere.TITLE_BEFORE:
        return [t.before] if t.before else []
    return t.older


def field_values(row: SearchRow, name: str) -> list[str]:
    if name.startswith("titles."):
        values: list[str] = getattr(row.titles, name.removeprefix("titles."))
        return values
    found: list[str] = getattr(row, name)
    return found


def holds(test: ScoreTest, row: SearchRow, text_hits: set[str]) -> bool:
    if test.kind is TestKind.TEXT:
        return test.key in text_hits
    if test.kind is TestKind.HAS:
        return test.value in field_values(row, test.field)
    if test.kind is TestKind.STRENGTH:
        n = row.category_strength.get(test.value, 0)
        return n >= test.low and (test.high is None or n <= test.high)
    if test.kind is TestKind.EXACT_TITLE:
        return any(t.strip().lower() == test.value for t in titles_at(row, test.where))
    return True  # ALWAYS


def met(clause: ScoreClause, row: SearchRow, text_hits: set[str]) -> bool:
    return all(holds(t, row, text_hits) for t in clause.must) and not any(
        holds(t, row, text_hits) for t in clause.must_not
    )


def explain(
    asked: Asked, clauses: list[ScoreClause], row: SearchRow, text_hits: set[str]
) -> MatchScore | None:
    """The match % of `row` in parts, from the same clauses the search ranked by.

    `text_hits` holds the keys of the text tests the engine found true for this resume."""
    if not clauses:
        return None
    hits = [c for c in clauses if met(c, row, text_hits)]
    via = {c.item: c.via for c in hits if c.via is not None}
    matched, missing = _terms(asked, row, via, text_hits)
    earned = earned_parts(asked, hits)
    return MatchScore(
        total=round(sum(earned.values())),
        coverage=coverage(len(matched), len(missing)),
        matched=matched,
        missing=missing,
        **{p: round(100 * points / full_points(asked, p)) for p, points in earned.items()},
    )


def coverage(matched: int, missing: int) -> int:
    """Share of asked terms found at all (100 when no terms were asked)."""
    return round(100 * matched / (matched + missing)) if matched + missing else 100


def full_points(asked: Asked, part: str) -> float:
    """How many of the 100 points a part is worth for this search."""
    return WEIGHTS[part] * 100 / sum(WEIGHTS[p] for p in asked.parts())


def earned_parts(asked: Asked, hits: list[ScoreClause]) -> dict[str, float]:
    return {p: sum(c.points for c in hits if c.part == p) for p in asked.parts()}


def _terms(
    asked: Asked, row: SearchRow, via: dict[int, MatchVia], text_hits: set[str]
) -> tuple[list[MatchedTerm], list[str]]:
    matched: list[MatchedTerm] = []
    missing: list[str] = []
    for i, (term, skill) in enumerate(asked.items()):
        found = via.get(i)
        if found is None and i < len(asked.concepts):
            listed = any(holds(t, row, text_hits) for t in listed_tests(asked.concepts[i]))
            found = MatchVia.LISTED if listed else None
        if found is None:
            missing.append(term)
        else:
            matched.append(MatchedTerm(term=term, via=found, skill=skill))
    return matched, missing
