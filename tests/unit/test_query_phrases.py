import pytest

from app.services.kb_graph import term_key
from app.services.query_phrases import (
    CertSpan,
    cert_spans,
    cert_subject,
    place_candidates,
    place_runs,
    read_phrases,
    read_seniority,
    read_years,
    without_cert_markers,
    without_place,
    without_words,
    word_runs,
)


@pytest.mark.parametrize(
    ("query", "low", "high", "rest"),
    [
        ("python 5+ years", 5, None, "python"),
        ("5 years python", 5, None, "python"),
        ("python 3-5 years", 3, 5, "python"),
        ("python 3 to 5 yrs", 3, 5, "python"),
        ("python 5 to 3 years", 3, 5, "python"),  # written backwards: still a range
        ("at least 4 years java", 4, None, "java"),
        ("under 2 years java", None, 2, "java"),
        ("up to 2.5 years", None, 2.5, ""),
        ("python", None, None, "python"),
        ("python 100 years", None, None, "python 100 years"),  # not years of experience
    ],
)
def test_years_phrases(query: str, low: float | None, high: float | None, rest: str) -> None:
    assert read_years(term_key(query)) == (low, high, rest)


@pytest.mark.parametrize(
    ("query", "level", "band", "words", "rest"),
    [
        ("senior data engineer", "senior", (5, None), ["senior"], "data engineer"),
        ("Sr. Java dev", "senior", (5, None), ["sr"], "java dev"),
        ("entry-level analyst", "junior", (0, 2), ["entry"], "analyst"),
        ("mid level qa", "mid", (2, 5), ["mid"], "qa"),
        ("staff engineer", "lead", (8, None), ["staff"], "engineer"),
        ("data engineer", None, None, [], "data engineer"),
    ],
)
def test_seniority_words_score_and_leave_the_text(
    query: str,
    level: str | None,
    band: tuple[float, float | None] | None,
    words: list[str],
    rest: str,
) -> None:
    assert read_seniority(term_key(query)) == (level, band, words, rest)


def test_read_phrases_takes_years_then_seniority() -> None:
    p = read_phrases(term_key("Senior Python engineer, 6+ years"))
    assert (p.text, p.min_years, p.max_years) == ("python engineer", 6, None)
    assert (p.seniority, p.band, p.title_words) == ("senior", (5, None), ["senior"])


def test_place_candidates_longest_first_and_removal() -> None:
    text = term_key("python developer in New York City")
    assert place_candidates(text) == ["new york city", "new york", "new"]
    assert place_candidates("python based in austin") == ["austin"]
    assert place_candidates("python developer") == []
    assert without_place("python based in austin tx", "austin tx") == "python"
    assert without_place("python in austin", "austin") == "python"


def test_cert_phrases_find_the_subject_on_either_side() -> None:
    known = {"aws", "kubernetes", "google cloud"}
    [before] = cert_spans("devops engineer aws certified")
    assert before == CertSpan("devops engineer aws", "")
    assert cert_subject(before, known) == "aws"
    [after] = cert_spans("certified in google cloud architect")
    assert cert_subject(after, known) == "google cloud"
    [unknown] = cert_spans("cissp certification")
    assert cert_subject(unknown, known) is None
    assert without_cert_markers("aws certified devops") == "aws devops"
    assert without_cert_markers("certified in kubernetes") == "kubernetes"


def test_word_runs_longest_first_then_in_order() -> None:
    assert word_runs(["a", "b", "c", "d"], longest=2) == ["a b", "b c", "c d", "a", "b", "c", "d"]
    assert word_runs([]) == []


def test_place_runs_skip_name_parts_alone() -> None:
    assert place_runs(["new", "york"]) == ["new york", "york"]
    assert place_runs(["co"]) == []


def test_without_words_takes_out_the_run_or_each_word() -> None:
    assert without_words("python austin tx dev", "austin tx") == "python dev"
    assert without_words("austin python tx", "austin tx") == "python"
