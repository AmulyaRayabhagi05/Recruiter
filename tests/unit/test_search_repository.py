"""The query builders, checked offline. What Atlas does with them is tested in
tests/integration/test_search_repository.py."""

from typing import Any

import pytest
from pymongo.errors import OperationFailure, ServerSelectionTimeoutError

from app.core.errors import InputValidationError, UpstreamError
from app.models.search import SearchPlan, SkillFilter, SortOrder
from app.repositories.indexes import KB_SYNONYM_MAPPING, RESUME_SEARCH_INDEX
from app.repositories.search_repository import (
    CATEGORY_BOOST,
    HIGHLIGHT_PATHS,
    SKILL_BOOSTS,
    TEXT_PATHS,
    MongoSearchRepository,
    compound,
    facet_stage,
    filter_clauses,
    rank_clauses,
    search_stage,
    skill_clause,
    to_facets,
    to_highlight,
    to_row,
)


def test_skill_clause_accepts_stated_implied_certified_or_unmapped() -> None:
    clause = skill_clause(SkillFilter(ids=["aws"], term="amazon web services"))
    paths = [c["in"]["path"] for c in clause["compound"]["should"]]
    assert paths == ["skills", "skill_ancestors", "certifications.skills", "unmapped_skills"]
    assert clause["compound"]["minimumShouldMatch"] == 1
    unknown = skill_clause(SkillFilter(term="databricks"))
    assert unknown["compound"]["should"] == [
        {"in": {"path": "unmapped_skills", "value": ["databricks"]}}
    ]


def test_filter_clauses_cover_every_filter() -> None:
    plan = SearchPlan(
        required_skills=[SkillFilter(ids=["aws"], term="aws")],
        categories=["cloud"],
        companies=["acme"],
        titles=["sre"],
        locations=["austin, tx"],
        languages=["english", "spanish"],
        cert_skills=["aws"],
        cert_names=["exact cert"],
        min_years=3,
    )
    clauses = filter_clauses(plan)
    assert {"in": {"path": "jobs.company", "value": ["acme"]}} in clauses
    assert {"in": {"path": "location", "value": ["austin, tx"]}} in clauses
    # Each language is required (all of), not alternatives.
    assert {"equals": {"path": "languages.language", "value": "spanish"}} in clauses
    certs = next(c for c in clauses if "compound" in c and len(c["compound"]["should"]) == 2)
    assert [c["in"]["path"] for c in certs["compound"]["should"]] == [
        "certifications.skills",
        "certifications.name",
    ]
    assert {"range": {"path": "years_experience", "gte": 3}} in clauses
    assert len(clauses) == 9
    assert filter_clauses(SearchPlan()) == []


def test_rank_clauses_put_work_evidence_first() -> None:
    clauses = rank_clauses(SearchPlan(text="aws fintech", skills=["aws"]))
    text, fuzzy, *skills = clauses
    assert text["text"]["synonyms"] == KB_SYNONYM_MAPPING
    assert text["text"]["matchCriteria"] == "any" and text["text"]["path"] == TEXT_PATHS
    assert "fuzzy" in fuzzy["text"] and "synonyms" not in fuzzy["text"]
    assert fuzzy["text"]["path"] == HIGHLIGHT_PATHS
    boosts = [(c["equals"]["path"], c["equals"]["score"]["boost"]["value"]) for c in skills]
    assert boosts == list(SKILL_BOOSTS)
    assert [p for p, _ in boosts] == [
        "evidenced_skills",
        "evidenced_ancestors",
        "certifications.skills",
        "skills",
        "skill_ancestors",
    ]
    assert [b for _, b in boosts] == sorted((b for _, b in boosts), reverse=True)


def test_categories_rank_by_strength_and_title() -> None:
    plan = SearchPlan(categories=["cloud"], rank_categories=["cloud", "operating-systems"])
    strength, title, _, os_title = rank_clauses(plan)
    assert strength["exists"]["path"] == "category_strength.cloud"
    function = strength["exists"]["score"]["function"]["multiply"]
    assert function[0] == {"constant": CATEGORY_BOOST} and "log1p" in function[1]
    assert title["text"]["path"] == ["jobs.title", "headline"]
    assert os_title["text"]["query"] == "operating systems"


def test_compound_browses_everything_when_nothing_is_asked() -> None:
    assert compound(SearchPlan()) == {"compound": {"filter": [{"exists": {"path": "name"}}]}}
    asked = compound(SearchPlan(text="aws", categories=["cloud"]))["compound"]
    assert asked["minimumShouldMatch"] == 1 and len(asked["filter"]) == 1


BY_YEARS = {"years_experience": -1, "updated_at": -1}


@pytest.mark.parametrize(
    ("plan", "sort"),
    [
        (SearchPlan(text="aws"), None),  # relevance: Atlas' own score order
        (SearchPlan(), {"updated_at": -1}),  # nothing to rank by: newest first
        (SearchPlan(sort=SortOrder.EXPERIENCE), BY_YEARS),
        (SearchPlan(text="aws", sort=SortOrder.NEWEST), {"updated_at": -1}),
        (SearchPlan(skills=["aws"], sort=SortOrder.EXPERIENCE), BY_YEARS),
    ],
)
def test_search_stage_sort(plan: SearchPlan, sort: dict[str, int] | None) -> None:
    stage = search_stage(plan, None)["$search"]
    assert stage["index"] == RESUME_SEARCH_INDEX
    assert stage.get("sort") == sort
    assert ("highlight" in stage) is bool(plan.text)


def test_highlights_only_the_section_text() -> None:
    assert set(HIGHLIGHT_PATHS) <= set(TEXT_PATHS)
    assert "sections.experience" in HIGHLIGHT_PATHS and "jobs.company" not in HIGHLIGHT_PATHS
    stage = search_stage(SearchPlan(text="aws"), None)["$search"]
    assert stage["highlight"] == {"path": HIGHLIGHT_PATHS, "maxNumPassages": 1}


def test_search_stage_continues_after_a_token() -> None:
    assert search_stage(SearchPlan(), "tok")["$search"]["searchAfter"] == "tok"


def test_facet_stage_counts_the_same_query() -> None:
    plan = SearchPlan(text="aws")
    meta = facet_stage(plan)["$searchMeta"]
    assert meta["facet"]["operator"] == compound(plan)
    assert set(meta["facet"]["facets"]) == {
        "categories",
        "skills",
        "locations",
        "companies",
        "certifications",
        "languages",
    }
    assert meta["count"] == {"type": "total"}


def test_to_highlight_names_the_section() -> None:
    raw = {
        "path": "sections.experience",
        "texts": [
            {"value": "Ran ", "type": "text"},
            {"value": "Kubernetes", "type": "hit"},
            {"value": " on ", "type": "text"},
            {"value": "Kubernetes", "type": "hit"},
        ],
    }
    h = to_highlight(raw)
    assert (h.section, h.hits) == ("experience", ["Kubernetes"])
    assert h.snippet == "Ran Kubernetes on Kubernetes"
    assert to_highlight({"path": "headline", "texts": []}).section == "headline"


def test_to_row_flattens_certifications_and_orders_highlights() -> None:
    doc: dict[str, Any] = {
        "_id": "a" * 24,
        "name": "Ann",
        "updated_at": "2026-01-01T00:00:00Z",
        "token": "t",
        "cert_skills": [["aws"], ["kubernetes", "cloud"]],
        "highlights": [
            {"path": "summary", "score": 1.0, "texts": [{"value": "low", "type": "hit"}]},
            {"path": "headline", "score": 2.0, "texts": [{"value": "high", "type": "hit"}]},
        ],
    }
    r = to_row(doc)
    assert r.cert_skills == ["aws", "kubernetes", "cloud"]
    assert [h.section for h in r.highlights] == ["headline", "summary"]


def test_to_facets() -> None:
    total, facets = to_facets(
        {"count": {"total": 7}, "facet": {"skills": {"buckets": [{"_id": "aws", "count": 3}]}}}
    )
    assert total == 7 and facets.skills[0].value == "aws" and facets.categories == []
    assert to_facets({}) == (0, to_facets({})[1])


class _Failing:
    """A collection whose aggregate fails the way the driver does."""

    def __init__(self, exc: Exception) -> None:
        self.exc = exc

    async def aggregate(self, pipeline: list[Any]) -> Any:
        raise self.exc


def _repo(exc: Exception) -> MongoSearchRepository:
    return MongoSearchRepository({"resumes": _Failing(exc)})  # type: ignore[arg-type]


async def test_a_token_we_did_not_issue_is_a_client_error() -> None:
    repo = _repo(OperationFailure("Invalid searchAfter token", code=8))
    with pytest.raises(InputValidationError):
        await repo.search(SearchPlan(), 10, "forged")


@pytest.mark.parametrize(
    "exc", [OperationFailure("index not found", code=8), ServerSelectionTimeoutError("down")]
)
async def test_engine_failures_are_upstream_errors(exc: Exception) -> None:
    with pytest.raises(UpstreamError):
        await _repo(exc).search(SearchPlan(), 10, None)
    with pytest.raises(UpstreamError):
        await _repo(exc).facets(SearchPlan())
