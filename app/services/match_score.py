"""Match %: how much of what the recruiter asked for a resume has, in a form people can read.

The search engine's raw score (BM25) is not a percentage and means nothing to a recruiter,
so each result also gets a coverage score with the matched and missing terms listed.
Ranking stays with the search engine; this number explains it.

Credits are provisional: the Phase 7 checkpoint decides how a parent match counts and how
coverage combines with semantic similarity.
"""

from typing import NamedTuple

from app.models.search import MatchedTerm, MatchScore, MatchVia, SearchRow
from app.services.kb_graph import term_key

CREDIT = {
    MatchVia.SKILL: 1.0,
    MatchVia.PARENT: 0.75,  # asked for cloud, has aws: a match, but less certain
    MatchVia.TEXT: 0.5,  # the words appear, but not as a stated skill
}


class Concept(NamedTuple):
    """One thing the search asked for: a known skill (term = its name), or plain words."""

    term: str
    skill: str | None = None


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


def how_matched(concept: Concept, row: SearchRow, words: set[str]) -> MatchVia | None:
    if concept.skill and concept.skill in (*row.skills, *row.cert_skills):
        return MatchVia.SKILL
    if concept.skill is None and concept.term in row.unmapped_skills:
        return MatchVia.SKILL
    if concept.skill and concept.skill in (*row.skill_ancestors, *row.skill_categories):
        return MatchVia.PARENT
    if all(found(w, words) for w in term_key(concept.term).split()):
        return MatchVia.TEXT
    return None


def match_score(concepts: list[Concept], row: SearchRow) -> MatchScore | None:
    """Coverage of `concepts` by `row`, 0-100. None when nothing was asked for."""
    if not concepts:
        return None
    words = {w for h in row.highlights for hit in h.hits for w in term_key(hit).split()}
    matched: list[MatchedTerm] = []
    missing: list[str] = []
    for concept in concepts:
        via = how_matched(concept, row, words)
        if via is None:
            missing.append(concept.term)
        else:
            matched.append(MatchedTerm(term=concept.term, via=via, skill=concept.skill))
    percent = round(100 * sum(CREDIT[m.via] for m in matched) / len(concepts))
    return MatchScore(total=percent, coverage=percent, matched=matched, missing=missing)
