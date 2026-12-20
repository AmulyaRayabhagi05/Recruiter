from datetime import date

import pytest

from app.models.resume import Job
from app.models.search import MatchVia
from app.services.match_score import (
    Asked,
    Concept,
    by_recency,
    category_credit,
    concept_credit,
    experience_fit,
    match_score,
    near,
    title_fit,
    unknown_term_via,
)
from tests.fakes.fake_search_repository import highlight, row

CURRENT = Job(company="A", title="Cyber Security Analyst", start=date(2024, 1, 1))
OLD = Job(company="B", title="Python Developer", start=date(2018, 1, 1), end=date(2023, 12, 1))


@pytest.mark.parametrize(
    ("a", "b", "close"),
    [
        ("pythn", "python", True),  # one letter missing
        ("python", "python", True),
        ("java", "javb", True),  # one substitution
        ("pyhton", "python", False),  # a swap is two edits
        ("go", "rust", False),
        ("ab", "ba", False),
    ],
)
def test_near_is_one_edit_either_way(a: str, b: str, close: bool) -> None:
    assert near(a, b) is close and near(b, a) is close


def test_a_skill_counts_only_when_the_work_shows_it() -> None:
    r = row(
        1,
        skills=["python", "go"],
        evidenced_skills=["python"],
        evidenced_ancestors=["programming"],
        cert_skills=["aws"],
        skill_ancestors=["cloud"],
        unmapped_skills=["quarkus"],
    )
    words, work = {"fintech"}, {"databricks"}

    def via(c: Concept) -> tuple[MatchVia | None, float]:
        return concept_credit(c, r, words, work)

    assert via(Concept("Python", "python")) == (MatchVia.SKILL, 1.0)
    assert via(Concept("Programming", "programming")) == (MatchVia.PARENT, 0.75)
    assert via(Concept("AWS", "aws")) == (MatchVia.CERTIFIED, 0.5)
    assert via(Concept("Go", "go")) == (MatchVia.LISTED, 0.0)  # listed, never used
    assert via(Concept("Cloud", "cloud")) == (MatchVia.LISTED, 0.0)
    assert via(Concept("quarkus")) == (MatchVia.LISTED, 0.0)
    assert via(Concept("databricks")) == (MatchVia.SKILL, 1.0)  # unknown term seen in work
    assert via(Concept("Rust", "rust")) == (None, 0.0)


def test_category_credit_grows_with_skills_used_in_it() -> None:
    r = row(1, category_strength={"security": 2}, skill_categories=["security", "cloud"])
    sec, cloud = Concept("Security", "security", True), Concept("Cloud", "cloud", True)
    assert concept_credit(sec, r, set(), set()) == (MatchVia.SKILL, pytest.approx(2 / 3))
    assert concept_credit(cloud, r, set(), set()) == (MatchVia.LISTED, 0.0)
    assert concept_credit(Concept("Data", "data", True), r, set(), set()) == (None, 0.0)


def test_title_fit_prefers_the_current_job() -> None:
    assert [j.title for j in by_recency([OLD, CURRENT])] == [CURRENT.title, OLD.title]
    cats = {CURRENT.title: {"security"}, OLD.title: {"programming"}}
    assert title_fit(Asked(concepts=[Concept("S", "security", True)]), [OLD, CURRENT], cats) == 1
    assert title_fit(Asked(words=["python", "developer"]), [OLD, CURRENT], cats) == 0.7
    assert title_fit(Asked(titles=["cyber security analyst"]), [OLD, CURRENT], cats) == 1
    assert title_fit(Asked(words=["nurse"]), [CURRENT], cats) == 0
    assert title_fit(Asked(words=["nurse"]), [], cats) == 0


@pytest.mark.parametrize(
    ("years", "low", "high", "fit"),
    [(None, 3, None, 0), (6, 3, None, 1), (1.5, 3, None, 0.5), (12, 3, 10, 0.8), (5, None, 10, 1)],
)
def test_experience_fit(
    years: float | None, low: float | None, high: float | None, fit: float
) -> None:
    assert experience_fit(years, low, high) == fit


def test_match_score_weighs_only_the_asked_parts() -> None:
    r = row(
        1,
        skills=["python", "go"],
        evidenced_skills=["python"],
        years_experience=4,
        jobs=[CURRENT],
        highlights=[highlight("summary", "Fintech")],
    )
    asked = Asked(
        concepts=[Concept("Python", "python"), Concept("Go", "go")],
        words=["fintech", "analyst"],
        min_years=8,
        requirements=True,
    )
    score = match_score(asked, r)
    assert score is not None
    assert (score.skills, score.keywords, score.title, score.experience) == (50, 50, 50, 50)
    assert score.requirements == 100 and score.certifications is None
    # (40*.5 + 10*.5 + 20*.5 + 20*.5 + 5*1) / 95
    assert score.total == 53
    assert [(m.term, m.via) for m in score.matched] == [
        ("Python", MatchVia.SKILL),
        ("Go", MatchVia.LISTED),
        ("fintech", MatchVia.TEXT),
    ]
    assert score.missing == ["analyst"] and score.coverage == 75


def test_filters_alone_still_score_and_nothing_asked_means_no_score() -> None:
    certified = match_score(Asked(certifications=True), row(1))
    assert certified is not None and certified.total == 100 and certified.coverage == 100
    assert match_score(Asked(), row(1)) is None


def test_unknown_terms_need_work_evidence_and_categories_need_strength() -> None:
    r = row(1, unmapped_skills=["quarkus"], category_strength={"cloud": 5})
    assert unknown_term_via("databricks", r, {"databricks"}) is MatchVia.SKILL
    assert unknown_term_via("quarkus", r, set()) is MatchVia.LISTED
    assert unknown_term_via("rust", r, set()) is None
    assert category_credit("cloud", r) == (MatchVia.SKILL, 1.0)  # capped at full credit
