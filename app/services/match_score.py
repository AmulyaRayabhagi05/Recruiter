"""Match %: an ATS-style fit score, explained in parts a recruiter can read.

Like an ATS scanning a resume against what was asked, each result is scored in parts:

| Part | Weight | Full marks when |
|---|---|---|
| skills | 40 | every asked skill is used in work experience or projects |
| keywords | 20 | every other asked word appears in work experience or projects |
| experience | 20 | years are in the asked range |
| title | 10 | every asked title word / title / category is in the current job title |
| certifications | 5 | an asked certification is held |
| requirements | 5 | company / location / language filters are met |
| preferred | 10 | every nice-to-have skill of a job description is used at work |

Only the parts a search asks about count; their weights are scaled back to 100. The user's
rule (2026-12-19): **a skill counts only when the work shows it**. A skill that is only
listed earns nothing and is reported as `listed`.

The title is a bonus, not a gate (the user's rule, 2026-12-20): a searched word ("monolith")
counts fully when the work shows it, and earns half its title credit there too. Before, the
title outweighed the word 2 to 1, so someone who built a monolith but never held it in a
title capped at 33%; now 83%, and 100% with it in the current title.

NLP and similar-resume search add **meaning** (how close the resume's embedding is to the
query's), worth 15 of the 100 by the user's choice (2026-12-20); the parts above share the
other 85. Small on purpose: meaning finds the right neighbourhood, the ATS parts decide.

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
    "title": 10,
    "experience": 20,
    "keywords": 20,
    "certifications": 5,
    "requirements": 5,
    # Nice-to-haves of a job description (Phase 10, the user's rule): a bonus worth a quarter
    # of required skills, and never reported as missing.
    "preferred": 10,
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
# A searched word in no title but in the work still earns this much of its title credit.
TITLE_FROM_WORK = 0.5
# A searched word only listed (skills, summary), not seen in the work: like a listed skill,
# it earns less (half, vs a skill's nothing: a free word has no "listed" field to tell).
WORD_ELSEWHERE = 0.5
CATEGORY_FULL = 3  # skills used at work in a category for full marks on it
LISTED_FIELDS = ("skills", "skill_ancestors", "skill_categories")
MEANING_POINTS = 15
# Closeness is rounded to 1/15 (one point of 15): the engine scores meaning with one
# clause per level, so fewer levels mean a cheaper query. A finer step changes no order a
# recruiter could see, since the % is shown as a whole number.
MEANING_LEVELS = 15


class Concept(NamedTuple):
    """One skill or category the search asked for (term = its name for display)."""

    term: str
    skill: str | None = None  # KB id; None for a term the KB doesn't know yet
    category: bool = False


@dataclass(frozen=True)
class Asked:
    """Everything a search (or later a job description) asks of a resume."""

    concepts: list[Concept] = field(default_factory=list)
    preferred: list[Concept] = field(default_factory=list)  # nice-to-haves: bonus only
    words: list[str] = field(default_factory=list)  # other words: keywords and title words
    title_words: list[str] = field(default_factory=list)  # judged in titles only ("senior")
    titles: list[str] = field(default_factory=list)  # exact title filters, lower-case
    # Categories naming the role ("data" in "data scientist"): judged in titles only.
    title_categories: list[str] = field(default_factory=list)
    min_years: float | None = None  # a filter: every result is in range
    max_years: float | None = None
    years_band: tuple[float, float | None] | None = None  # scored only: "senior" is 5+ years
    certifications: bool = False
    requirements: bool = False
    closeness: dict[str, float] | None = None  # resume id -> 0..1; None: meaning not asked

    @property
    def categories(self) -> list[str]:
        return [c.skill for c in self.concepts if c.category and c.skill]

    def title_items(self) -> list[tuple[TestKind, str]]:
        """Asked words, exact titles and categories, each judged against job titles."""
        return [
            *((TestKind.TEXT, w) for w in [*self.words, *self.title_words]),
            *((TestKind.EXACT_TITLE, t) for t in self.titles),
            *((TestKind.HAS, c) for c in [*self.categories, *self.title_categories]),
        ]

    def asks_years(self) -> bool:
        return self.min_years is not None or self.max_years is not None

    def parts(self) -> list[str]:
        asks = {
            "skills": bool(self.concepts),
            "title": bool(self.title_items()),
            "experience": self.asks_years() or self.years_band is not None,
            "keywords": bool(self.words),
            "certifications": self.certifications,
            "requirements": self.requirements,
            "meaning": self.closeness is not None,
            "preferred": bool(self.preferred),
        }
        return [part for part, yes in asks.items() if yes]

    def asks_anything(self) -> bool:
        return bool(self.parts())

    def items(self) -> list[tuple[str, str | None]]:
        """(display term, KB id) of the items clauses credit: concepts, words, preferred."""
        return (
            [(c.term, c.skill) for c in self.concepts]
            + [(w, None) for w in self.words]
            + [(c.term, c.skill) for c in self.preferred]
        )

    def concept_at(self, item: int) -> Concept | None:
        """The skill concept behind item `item`, if it is one (words are not)."""
        if item < len(self.concepts):
            return self.concepts[item]
        first_preferred = len(self.concepts) + len(self.words)
        return self.preferred[item - first_preferred] if item >= first_preferred else None

    def is_preferred(self, item: int) -> bool:
        return item >= len(self.concepts) + len(self.words)


def has(field_name: str, value: str) -> ScoreTest:
    return ScoreTest(kind=TestKind.HAS, field=field_name, value=value)


def text(value: str, where: TextWhere = TextWhere.ANYWHERE) -> ScoreTest:
    """Every word of `value` in the `where` text (the engine matches words, any case)."""
    return ScoreTest(kind=TestKind.TEXT, value=term_key(value), where=where)


def strength(category: str, low: int, high: int | None) -> ScoreTest:
    return ScoreTest(kind=TestKind.STRENGTH, value=category, low=low, high=high)


def years(low: float, high: float | None) -> ScoreTest:
    return ScoreTest(kind=TestKind.YEARS, low=low, high=high)


def among(ids: list[str]) -> ScoreTest:
    return ScoreTest(kind=TestKind.AMONG, values=tuple(sorted(ids)))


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


def concept_clauses(c: Concept, item: int, share: float, part: str = "skills") -> list[ScoreClause]:
    """Each way to meet an asked skill, excluding the better ways, so it scores once."""
    clauses: list[ScoreClause] = []
    better: list[ScoreTest] = []
    for via, credit, test in skill_ways(c):
        clauses.append(_clause(part, item, via, share * credit, test, [] if c.category else better))
        better = [*better, test]
    if not c.category:  # the words appear, but not as a used, implied or certified skill
        unless = [*better, *listed_tests(c)]
        points = share * CREDIT[MatchVia.TEXT]
        clauses.append(_clause(part, item, MatchVia.TEXT, points, text(c.term), unless))
    return clauses


def title_clauses(
    kind: TestKind, value: str, share: float, from_work: bool = False
) -> list[ScoreClause]:
    """One title item, credited by the most recent job whose title meets it; with
    `from_work` (a searched word), failing that by the work mentioning it."""
    levels = [*RECENCY, *([(TextWhere.WORK, TITLE_FROM_WORK)] if from_work else [])]
    clauses: list[ScoreClause] = []
    newer: list[ScoreTest] = []
    for where, credit in levels:
        if kind is TestKind.HAS:
            test = has(f"titles.{where}_categories", value)
        else:
            test = ScoreTest(kind=kind, value=value, where=where)
        clauses.append(_clause("title", -1, None, share * credit, test, newer))
        newer = [*newer, test]
    return clauses


def keyword_clauses(word: str, item: int, share: float) -> list[ScoreClause]:
    """A searched word: full credit in the work, less when only elsewhere."""
    work = text(word, TextWhere.WORK)
    return [
        _clause("keywords", item, MatchVia.TEXT, share, work, []),
        _clause("keywords", item, MatchVia.TEXT, share * WORD_ELSEWHERE, text(word), [work]),
    ]


def part_points(asked: Asked) -> dict[str, float]:
    """How many of the 100 points each asked part is worth for this search."""
    parts = asked.parts()
    others = [p for p in parts if p != "meaning"]
    meaning = (MEANING_POINTS if others else 100) if "meaning" in parts else 0
    total = sum(WEIGHTS[p] for p in others)
    points = {p: WEIGHTS[p] * (100 - meaning) / total for p in others}
    return points | ({"meaning": float(meaning)} if "meaning" in parts else {})


class MeaningScale(NamedTuple):
    """Cosine similarity mapped to 0..1 closeness: `floor` and below is 0, `full` is 1.

    Measured with bge-small on the 11k eval resumes (2026-12-20). A query against an
    unrelated resume scores ~0.56-0.65, a good match 0.75-0.87; two resumes, which share far
    more wording, ~0.70-0.74 typically and 0.88-0.91 for the nearest ones."""

    floor: float
    full: float


QUERY_SCALE = MeaningScale(floor=0.60, full=0.85)
RESUME_SCALE = MeaningScale(floor=0.75, full=0.95)


def closeness_of(
    nearest: list[tuple[str, float]], scale: MeaningScale, pool: int
) -> dict[str, float]:
    """Closeness of the `nearest` resumes ((id, cosine), closest first). Resumes outside
    the pool earn nothing, so when the pool is full its last cosine becomes the floor:
    closeness then falls to 0 at the pool's edge instead of dropping off a cliff there."""
    floor = scale.floor
    if len(nearest) >= pool and nearest:
        floor = max(floor, nearest[-1][1])
    span = scale.full - floor
    if span <= 0:
        return {}
    return {rid: min(1.0, max(0.0, (cos - floor) / span)) for rid, cos in nearest}


def meaning_clauses(closeness: dict[str, float], points: float) -> list[ScoreClause]:
    """One clause per closeness level: the resumes at that level earn its share."""
    levels: dict[int, list[str]] = {}
    for rid, c in closeness.items():
        if (level := round(c * MEANING_LEVELS)) > 0:
            levels.setdefault(level, []).append(rid)
    return [
        _clause("meaning", -1, None, points * level / MEANING_LEVELS, among(ids), [])
        for level, ids in sorted(levels.items())
    ]


def title_part(asked: Asked, points: float) -> list[ScoreClause]:
    items = asked.title_items()
    words = set(asked.words)  # not title_words: "senior" in the work proves nothing
    return [
        clause
        for kind, value in items
        for clause in title_clauses(
            kind, value, points / len(items), kind is TestKind.TEXT and value in words
        )
    ]


def experience_clause(asked: Asked, points: float) -> ScoreClause:
    # A years filter returns only resumes in range, so they all earn it (a constant);
    # a band read from "senior" only scores, so it is a real test.
    if asked.asks_years() or asked.years_band is None:
        return _clause("experience", -1, None, points, ALWAYS, [])
    return _clause("experience", -1, None, points, years(*asked.years_band), [])


def score_clauses(asked: Asked) -> list[ScoreClause]:
    """The match % as clauses: a resume's % is the sum of points of the clauses it meets.

    Certifications and the other requirements are search filters, so every result meets
    them: they add a constant."""
    if not asked.asks_anything():
        return []
    points = part_points(asked)

    def share(part: str, count: int) -> float:
        return points[part] / count

    clauses: list[ScoreClause] = []
    for i, c in enumerate(asked.concepts):
        clauses += concept_clauses(c, i, share("skills", len(asked.concepts)))
    for i, w in enumerate(asked.words, start=len(asked.concepts)):
        clauses += keyword_clauses(w, i, share("keywords", len(asked.words)))
    first = len(asked.concepts) + len(asked.words)
    for i, c in enumerate(asked.preferred, start=first):
        clauses += concept_clauses(c, i, share("preferred", len(asked.preferred)), "preferred")
    if "title" in points:
        clauses += title_part(asked, points["title"])
    if "experience" in points:
        clauses.append(experience_clause(asked, points["experience"]))
    for part in ("certifications", "requirements"):
        if part in points:
            clauses.append(_clause(part, -1, None, points[part], ALWAYS, []))
    if asked.closeness is not None:
        clauses += meaning_clauses(asked.closeness, points["meaning"])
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


def in_range(value: float | None, test: ScoreTest) -> bool:
    return value is not None and value >= test.low and (test.high is None or value <= test.high)


def holds(test: ScoreTest, row: SearchRow, text_hits: set[str]) -> bool:
    if test.kind is TestKind.TEXT:
        return test.key in text_hits
    if test.kind is TestKind.HAS:
        return test.value in field_values(row, test.field)
    if test.kind is TestKind.STRENGTH:
        return in_range(row.category_strength.get(test.value, 0), test)
    if test.kind is TestKind.EXACT_TITLE:
        return any(t.strip().lower() == test.value for t in titles_at(row, test.where))
    if test.kind is TestKind.YEARS:
        return in_range(row.years_experience, test)
    return row.id in test.values if test.kind is TestKind.AMONG else True  # ALWAYS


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
    full = part_points(asked)
    return MatchScore(
        total=round(sum(earned.values())),
        coverage=coverage(len(matched), len(missing)),
        matched=matched,
        missing=missing,
        **{p: round(100 * points / full[p]) for p, points in earned.items()},
    )


def coverage(matched: int, missing: int) -> int:
    """Share of asked terms found at all (100 when no terms were asked)."""
    return round(100 * matched / (matched + missing)) if matched + missing else 100


def earned_parts(asked: Asked, hits: list[ScoreClause]) -> dict[str, float]:
    return {p: sum(c.points for c in hits if c.part == p) for p in asked.parts()}


def _terms(
    asked: Asked, row: SearchRow, via: dict[int, MatchVia], text_hits: set[str]
) -> tuple[list[MatchedTerm], list[str]]:
    matched: list[MatchedTerm] = []
    missing: list[str] = []
    for i, (term, skill) in enumerate(asked.items()):
        found = via.get(i)
        concept = asked.concept_at(i)
        if found is None and concept is not None:
            listed = any(holds(t, row, text_hits) for t in listed_tests(concept))
            found = MatchVia.LISTED if listed else None
        preferred = asked.is_preferred(i)
        if found is not None:
            matched.append(MatchedTerm(term=term, via=found, skill=skill, preferred=preferred))
        elif not preferred:  # a nice-to-have someone lacks is never "missing"
            missing.append(term)
    return matched, missing
