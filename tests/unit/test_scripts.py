"""The helper scripts other code relies on: synthetic data and the cloud guard."""

import argparse

import pytest

from app.services.kb_core import tags_for
from scripts.db_target import is_cloud, open_db
from scripts.synthetic_resumes import generate


def test_generate_is_deterministic() -> None:
    assert generate(20, seed=7) == generate(20, seed=7)
    assert generate(20, seed=7) != generate(20, seed=8)


def test_generated_resumes_are_consistent() -> None:
    resumes = generate(200)
    assert len({r.external_id for r in resumes}) == 200
    for r in resumes:
        assert (r.skill_ancestors, r.skill_categories) == tags_for(r.skills)
        assert r.jobs[0].end is None  # current job first
        assert r.years_experience is not None and r.years_experience > 0


@pytest.mark.parametrize(
    ("uri", "cloud"),
    [
        ("mongodb+srv://u:p@resumesearch.abc.mongodb.net", True),
        ("mongodb://localhost:27017/?directConnection=true", False),
    ],
)
def test_is_cloud(uri: str, cloud: bool) -> None:
    assert is_cloud(uri) is cloud


def test_open_db_refuses_cloud_without_flag() -> None:
    args = argparse.Namespace(uri="mongodb+srv://u:p@x.mongodb.net", db="d", allow_cloud=False)
    with pytest.raises(SystemExit, match="--allow-cloud"):
        open_db(args)
