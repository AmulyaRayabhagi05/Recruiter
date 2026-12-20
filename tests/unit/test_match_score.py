import pytest

from app.models.search import MatchVia
from app.services.match_score import Concept, how_matched, match_score, near
from tests.fakes.fake_search_repository import highlight, row


@pytest.mark.parametrize(
    ("a", "b", "close"),
    [
        ("pythn", "python", True),  # one letter missing
        ("python", "python", True),
        ("java", "javb", True),  # one substitution
        ("abc", "xbc", True),
        ("pyhton", "python", False),  # a swap is two edits
        ("go", "rust", False),
        ("ab", "ba", False),
    ],
)
def test_near_is_one_edit_either_way(a: str, b: str, close: bool) -> None:
    assert near(a, b) is close and near(b, a) is close


def test_how_matched_prefers_the_most_direct_evidence() -> None:
    r = row(
        1,
        skills=["python"],
        cert_skills=["aws"],
        skill_ancestors=["cloud"],
        skill_categories=["programming"],
        unmapped_skills=["databricks"],
    )
    words = {"fintech", "python"}
    assert how_matched(Concept("Python", "python"), r, words) is MatchVia.SKILL
    assert how_matched(Concept("AWS", "aws"), r, words) is MatchVia.SKILL  # certified
    assert how_matched(Concept("databricks"), r, words) is MatchVia.SKILL  # not in KB yet
    assert how_matched(Concept("Cloud", "cloud"), r, words) is MatchVia.PARENT
    assert how_matched(Concept("Programming", "programming"), r, words) is MatchVia.PARENT
    assert how_matched(Concept("fintec"), r, words) is MatchVia.TEXT  # typo tolerated
    assert how_matched(Concept("Go", "go"), r, words) is None


def test_match_score_weights_and_lists_what_is_missing() -> None:
    r = row(1, skills=["python"], skill_ancestors=["cloud"], highlights=[highlight("x", "Fintech")])
    concepts = [Concept("Python", "python"), Concept("Cloud", "cloud"), Concept("fintech")]
    concepts.append(Concept("Go", "go"))
    score = match_score(concepts, r)
    assert score is not None
    # (1 + 0.75 + 0.5 + 0) / 4
    assert score.total == score.coverage == 56
    assert [(m.term, m.via) for m in score.matched] == [
        ("Python", MatchVia.SKILL),
        ("Cloud", MatchVia.PARENT),
        ("fintech", MatchVia.TEXT),
    ]
    assert score.missing == ["Go"]


def test_nothing_asked_means_no_score() -> None:
    assert match_score([], row(1)) is None
