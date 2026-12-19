import pytest

from app.core.errors import InputValidationError
from app.services.kb_graph import compute_ancestors, ngram_keys, slugify, term_key


@pytest.mark.parametrize(
    ("raw", "key"),
    [
        ("React.JS,", "react.js"),
        ("C++", "c++"),
        ("C#", "c#"),
        (".NET", ".net"),
        ("  Node   JS ", "node js"),
        ("CI/CD", "ci cd"),
        ("AWS.", "aws"),
        ("...", ""),
    ],
)
def test_term_key(raw: str, key: str) -> None:
    assert term_key(raw) == key


@pytest.mark.parametrize(
    ("name", "slug"),
    [
        ("C++", "cplusplus"),
        ("C#", "csharp"),
        ("Amazon Redshift", "amazon-redshift"),
        ("!!", "skill"),
    ],
)
def test_slugify(name: str, slug: str) -> None:
    assert slugify(name) == slug


def test_ancestors_are_nearest_first_through_a_dag() -> None:
    graph = {
        "cloud": [],
        "devops": [],
        "aws": ["cloud"],
        "ec2": ["aws"],
        "k8s": ["devops", "cloud"],
    }
    got = compute_ancestors(graph)
    assert got["ec2"] == ["aws", "cloud"]
    assert got["k8s"] == ["devops", "cloud"]
    assert got["cloud"] == []


def test_cycle_is_rejected() -> None:
    with pytest.raises(InputValidationError, match="cycle"):
        compute_ancestors({"a": ["b"], "b": ["c"], "c": ["a"]})


def test_unknown_parent_is_rejected() -> None:
    with pytest.raises(InputValidationError, match="unknown parent"):
        compute_ancestors({"a": ["ghost"]})


def test_ngram_keys_skip_single_letters() -> None:
    grams = ngram_keys("AWS Certified: C Developer")
    assert "aws" in grams and "aws certified" in grams and "c developer" in grams
    assert "c" not in grams
