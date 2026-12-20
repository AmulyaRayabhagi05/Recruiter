import pytest

from app.models.resume import TitleLevels
from app.models.search import MatchVia, TextWhere
from app.services.match_score import (
    WEIGHTS,
    Asked,
    Concept,
    explain,
    score_clauses,
    text,
    text_tests,
)
from tests.fakes.fake_search_repository import row

AWS = Concept("AWS", "aws")


def score(asked: Asked, hits: set[str] = frozenset(), **fields: object):  # type: ignore[no-untyped-def]
    clauses = score_clauses(asked)
    return explain(asked, clauses, row(1, **fields), set(hits))


def test_best_clause_for_everything_adds_up_to_100() -> None:
    asked = Asked(concepts=[AWS], words=["fintech"], min_years=2, requirements=True)
    clauses = score_clauses(asked)
    best = {}
    for c in clauses:  # the best way to meet each item, plus every constant
        key = (c.part, c.item, c.must[0].where if c.part == "title" else None)
        best[key] = max(best.get(key, 0), c.points)
    title = max(v for (p, _, _), v in best.items() if p == "title")
    total = sum(v for (p, _, _), v in best.items() if p != "title") + title
    assert total == pytest.approx(100)
    assert {c.part for c in clauses} == {
        "skills",
        "keywords",
        "title",
        "experience",
        "requirements",
    }


@pytest.mark.parametrize(
    ("fields", "hits", "via", "skills"),
    [
        ({"evidenced_skills": ["aws"], "skills": ["aws"]}, set(), MatchVia.SKILL, 100),
        ({"evidenced_ancestors": ["aws"]}, set(), MatchVia.PARENT, 75),
        ({"cert_skills": ["aws"]}, set(), MatchVia.CERTIFIED, 50),
        ({}, {text("AWS").key}, MatchVia.TEXT, 50),  # the words, not the skill
        ({"skills": ["aws"]}, {text("AWS").key}, MatchVia.LISTED, 0),  # listed: no credit
        ({}, set(), None, 0),
    ],
)
def test_a_skill_counts_only_when_the_work_shows_it(
    fields: dict[str, object], hits: set[str], via: MatchVia | None, skills: int
) -> None:
    match = score(Asked(concepts=[AWS]), hits, **fields)
    assert match is not None and match.skills == skills == match.total
    assert [m.via for m in match.matched] == ([via] if via else [])
    assert match.missing == ([] if via else ["AWS"])


def test_unknown_skills_count_when_work_mentions_them() -> None:
    asked = Asked(concepts=[Concept("Databricks")])
    work, anywhere = text("Databricks", TextWhere.WORK).key, text("Databricks").key
    used = score(asked, {work, anywhere})
    assert used and used.total == 100 and used.matched[0].via is MatchVia.SKILL
    listed = score(asked, {anywhere}, unmapped_skills=["Databricks"])
    assert listed and listed.total == 0 and listed.matched[0].via is MatchVia.LISTED
    mentioned = score(asked, {anywhere})
    assert mentioned and mentioned.total == 50 and mentioned.matched[0].via is MatchVia.TEXT


@pytest.mark.parametrize(("strength", "part"), [(1, 33), (2, 67), (3, 100), (7, 100), (0, 0)])
def test_category_credit_grows_with_skills_used_in_it(strength: int, part: int) -> None:
    asked = Asked(concepts=[Concept("Security", "security", category=True)])
    match = score(asked, category_strength={"security": strength} if strength else {})
    assert match is not None and match.skills == part


def test_the_current_title_counts_most() -> None:
    titles = TitleLevels(now="Platform Engineer", before="SRE", older=["Java Developer"])
    asked = Asked(words=["sre"])
    clauses = score_clauses(asked)
    now, before, older = (text("sre", w).key for w in list(TextWhere)[2:])
    assert [c.points for c in clauses if c.part == "title"] == pytest.approx(
        [100 * 20 / 30 * r for r in (1.0, 0.7, 0.5)]
    )
    for hits, title in (({now}, 100), ({before}, 70), ({older}, 50), ({now, older}, 100)):
        match = explain(asked, clauses, row(1, titles=titles), hits)
        assert match and match.title == title


def test_exact_titles_and_title_categories() -> None:
    titles = TitleLevels(now="Security Analyst", now_categories=["security"], before="SRE")
    exact = score(Asked(titles=["sre"]), titles=titles)
    assert exact and exact.title == 70
    category = score(
        Asked(concepts=[Concept("Security", "security", category=True)]), titles=titles
    )
    assert category and category.title == 100 and category.skills == 0


def test_filters_add_a_constant_and_nothing_asked_has_no_score() -> None:
    match = score(Asked(min_years=3, certifications=True, requirements=True))
    assert match and (match.total, match.experience, match.certifications) == (100, 100, 100)
    assert match.skills is None and match.coverage == 100
    assert score_clauses(Asked()) == [] and explain(Asked(), [], row(1), set()) is None
    assert sum(WEIGHTS.values()) == 100


def test_text_tests_are_listed_once() -> None:
    clauses = score_clauses(Asked(concepts=[Concept("Databricks")], words=["databricks"]))
    keys = [t.key for t in text_tests(clauses)]
    assert len(keys) == len(set(keys)) and text("databricks").key in keys
