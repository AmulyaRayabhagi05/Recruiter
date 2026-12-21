import pytest

from app.models.resume import TitleLevels
from app.models.search import MatchVia, TextWhere
from app.services.match_score import (
    MEANING_LEVELS,
    QUERY_SCALE,
    WEIGHTS,
    Asked,
    Concept,
    MeaningScale,
    closeness_of,
    explain,
    part_points,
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
    work = text("sre", TextWhere.WORK).key
    assert [c.points for c in clauses if c.part == "title"] == pytest.approx(
        [100 * 10 / 30 * r for r in (1.0, 0.7, 0.5, 0.5)]
    )
    cases = (({now}, 100), ({before}, 70), ({older}, 50), ({now, older}, 100), ({work}, 50))
    for hits, title in cases:
        match = explain(asked, clauses, row(1, titles=titles), hits)
        assert match and match.title == title


@pytest.mark.parametrize(
    ("where", "total"),
    [
        ({TextWhere.WORK, TextWhere.ANYWHERE, TextWhere.TITLE_NOW}, 100),
        ({TextWhere.WORK, TextWhere.ANYWHERE}, 83),  # built one, never held the title
        ({TextWhere.ANYWHERE}, 33),  # only listed, not seen in the work
        (set(), 0),
    ],
)
def test_a_searched_word_counts_most_in_the_work_and_the_title_is_a_bonus(
    where: set[TextWhere], total: int
) -> None:
    match = score(Asked(words=["monolith"]), {text("monolith", w).key for w in where})
    assert match is not None and match.total == total


def test_seniority_words_get_no_title_credit_from_the_work() -> None:
    clauses = score_clauses(Asked(title_words=["senior"]))
    assert TextWhere.WORK not in {t.where for c in clauses for t in c.must}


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
    # a search's parts make 100; job descriptions add nice-to-haves, scaled back like the rest
    assert sum(WEIGHTS.values()) - WEIGHTS["preferred"] == 100


def test_text_tests_are_listed_once() -> None:
    clauses = score_clauses(Asked(concepts=[Concept("Databricks")], words=["databricks"]))
    keys = [t.key for t in text_tests(clauses)]
    assert len(keys) == len(set(keys)) and text("databricks").key in keys


def test_meaning_is_15_of_100_and_the_rest_share_85() -> None:
    points = part_points(Asked(concepts=[AWS], words=["fintech"], closeness={}))
    assert points["meaning"] == 15
    assert points["skills"] == pytest.approx(85 * 40 / 70)  # skills 40 of skills+title+keywords
    assert sum(points.values()) == pytest.approx(100)
    assert part_points(Asked(closeness={})) == {"meaning": 100}  # nothing else asked


def test_meaning_points_come_from_closeness_levels() -> None:
    near, far = f"{1:024x}", f"{2:024x}"
    asked = Asked(concepts=[AWS], closeness={near: 1.0, far: 0.5, "x" * 24: 0.01})
    clauses = [c for c in score_clauses(asked) if c.part == "meaning"]
    # 0.01 rounds to level 0: no clause; one clause per level present.
    assert [round(c.points, 3) for c in clauses] == [round(15 * 8 / MEANING_LEVELS, 3), 15]
    match = explain(asked, score_clauses(asked), row(1, evidenced_skills=["aws"]), set())
    assert match is not None and (match.meaning, match.total) == (100, 100)
    other = explain(asked, score_clauses(asked), row(2), set())
    assert other is not None and other.meaning == 53  # level 8 of 15


def test_no_meaning_part_unless_asked() -> None:
    match = score(Asked(concepts=[AWS]), evidenced_skills=["aws"])
    assert match is not None and match.meaning is None


@pytest.mark.parametrize(("years", "part"), [(6.0, 100), (5.0, 100), (3.0, 0), (None, 0)])
def test_a_seniority_band_scores_years_without_filtering(years: float | None, part: int) -> None:
    asked = Asked(words=["engineer"], title_words=["senior"], years_band=(5, None))
    match = score(asked, years_experience=years)
    assert match is not None and match.experience == part


def test_a_years_filter_wins_over_the_band() -> None:
    asked = Asked(concepts=[AWS], min_years=2, years_band=(5, None))
    match = score(asked, years_experience=3.0)
    assert match is not None and match.experience == 100  # in the filtered range


def test_seniority_words_are_judged_in_titles_only() -> None:
    asked = Asked(title_words=["senior"])
    assert asked.parts() == ["title"]
    now = TitleLevels(now="Senior Engineer")
    clauses = score_clauses(asked)
    assert {c.part for c in clauses} == {"title"}
    hits = {t.key for t in text_tests(clauses) if t.where is TextWhere.TITLE_NOW}
    match = explain(asked, clauses, row(1, titles=now), hits)
    assert match is not None and match.title == 100 and match.keywords is None


def test_closeness_scale_and_the_pool_edge() -> None:
    scale = MeaningScale(floor=0.6, full=0.8)
    assert closeness_of([("a", 0.9), ("b", 0.7), ("c", 0.5)], scale, pool=10) == {
        "a": 1.0,
        "b": pytest.approx(0.5),
        "c": 0.0,
    }
    # A full pool: its last resume is the floor, so closeness reaches 0 at the edge.
    full = closeness_of([("a", 0.8), ("b", 0.7)], scale, pool=2)
    assert full == {"a": 1.0, "b": 0.0}
    assert closeness_of([("a", 0.99), ("b", 0.95)], scale, pool=2) == {}  # nothing to tell apart
    assert closeness_of([], QUERY_SCALE, pool=5) == {}


def test_nice_to_haves_are_a_smaller_bonus_and_never_missing() -> None:
    kafka = Concept("Kafka", "kafka")
    asked = Asked(concepts=[AWS], words=["fintech"], preferred=[kafka])
    both = score(asked, evidenced_skills=["aws", "kafka"], skills=["aws", "kafka"])
    assert both and both.preferred == 100 and both.missing == ["fintech"]
    assert [(t.term, t.preferred) for t in both.matched] == [("AWS", False), ("Kafka", True)]
    required_only = score(asked, evidenced_skills=["aws"], skills=["aws"])
    assert required_only and required_only.preferred == 0
    assert required_only.missing == ["fintech"]  # Kafka is not missing
    # Of skills 40, title 10 (the word), keywords 20 and nice-to-haves 10: a quarter of skills.
    assert (required_only.total, both.total) == (50, round(100 * 50 / 80))
