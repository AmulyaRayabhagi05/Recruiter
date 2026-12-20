"""The query builders, checked offline. What Atlas does with them is tested in
tests/integration/test_search_repository.py."""

from typing import Any

import pytest
from pymongo.errors import OperationFailure, ServerSelectionTimeoutError

from app.core.errors import InputValidationError, UpstreamError
from app.models.search import (
    ScoreClause,
    ScoreTest,
    SearchPlan,
    SkillFilter,
    SortOrder,
    TestKind,
    TextWhere,
)
from app.repositories.indexes import KB_SYNONYM_MAPPING, RESUME_SEARCH_INDEX
from app.repositories.search_repository import (
    HIGHLIGHT,
    HIGHLIGHT_PATHS,
    TEXT_PATHS,
    WORK_PATHS,
    MongoSearchRepository,
    compound,
    decode_hits,
    facet_stage,
    filter_clauses,
    operator_of,
    score_operator,
    search_stage,
    skill_clause,
    text_hits_stage,
    to_facets,
    to_highlight,
    to_row,
)
from app.services.match_score import Asked, Concept, has, score_clauses, strength, text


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


def test_each_kind_of_score_test_becomes_an_operator() -> None:
    assert operator_of(has("cert_skills", "aws")) == {
        "equals": {"path": "certifications.skills", "value": "aws"}
    }
    assert operator_of(strength("cloud", 2, 2)) == {
        "range": {"path": "category_strength.cloud", "gte": 2, "lte": 2}
    }
    assert "lte" not in operator_of(strength("cloud", 3, None))["range"]
    words = operator_of(text("Amazon Web", TextWhere.WORK))["compound"]["must"]
    assert len(words) == 2  # every word, each with synonyms or one typo
    synonyms, fuzzy = words[0]["compound"]["should"]
    assert synonyms["text"]["synonyms"] == KB_SYNONYM_MAPPING and "fuzzy" in fuzzy["text"]
    assert synonyms["text"]["path"] == WORK_PATHS
    title = ScoreTest(kind=TestKind.EXACT_TITLE, value="sre", where=TextWhere.TITLE_BEFORE)
    assert operator_of(title) == {"in": {"path": "titles.before", "value": ["sre"]}}
    assert operator_of(ScoreTest(kind=TestKind.ALWAYS)) == {"exists": {"path": "name"}}


def test_score_operator_adds_its_points_once_unless_excluded() -> None:
    clause = ScoreClause(
        part="skills", item=0, points=7.5, must=[has("skills", "aws")], must_not=[has("x", "y")]
    )
    body = score_operator(clause)["compound"]
    assert body["score"] == {"constant": {"value": 7.5}}
    assert len(body["must"]) == 1 and len(body["mustNot"]) == 1
    assert "mustNot" not in score_operator(clause.model_copy(update={"must_not": []}))["compound"]


def test_compound_filters_by_the_query_and_scores_by_the_clauses() -> None:
    assert compound(SearchPlan()) == {"compound": {"filter": [{"exists": {"path": "name"}}]}}
    clauses = score_clauses(Asked(concepts=[Concept("AWS", "aws")]))
    body = compound(SearchPlan(text="aws", skills=["aws"], scoring=clauses))["compound"]
    assert body["minimumShouldMatch"] == 0 and len(body["should"]) == len(clauses)
    (query,) = body["filter"]  # matches the words or a skill named in them
    paths = [c.get("in", {}).get("path") for c in query["compound"]["should"]]
    assert paths[-3:] == ["skills", "skill_ancestors", "certifications.skills"]


BY_YEARS = {"years_experience": -1, "updated_at": -1}
SCORED = score_clauses(Asked(words=["aws"]))


@pytest.mark.parametrize(
    ("plan", "sort"),
    [
        (SearchPlan(text="aws", scoring=SCORED), None),  # by score, which is the match %
        (SearchPlan(), {"updated_at": -1}),  # nothing to score: newest first
        (SearchPlan(sort=SortOrder.EXPERIENCE), BY_YEARS),
        (SearchPlan(text="aws", scoring=SCORED, sort=SortOrder.NEWEST), {"updated_at": -1}),
    ],
)
def test_search_stage_sort(plan: SearchPlan, sort: dict[str, int] | None) -> None:
    stage = search_stage(plan, None)["$search"]
    assert stage["index"] == RESUME_SEARCH_INDEX
    assert stage.get("sort") == sort


def test_highlights_come_from_the_page_check_when_scoring() -> None:
    assert set(HIGHLIGHT_PATHS) <= set(TEXT_PATHS)
    assert "sections.experience" in HIGHLIGHT_PATHS and "jobs.company" not in HIGHLIGHT_PATHS
    assert search_stage(SearchPlan(text="aws"), None)["$search"]["highlight"] == HIGHLIGHT
    assert "highlight" not in search_stage(SearchPlan(text="aws", scoring=SCORED), None)["$search"]
    stage = text_hits_stage(["0" * 24], [text("aws")])["$search"]
    assert stage["highlight"] == HIGHLIGHT
    assert stage["compound"]["should"][0]["compound"]["score"] == {"constant": {"value": 1.0}}


def test_decode_hits_reads_the_power_of_two_score() -> None:
    tests = [text("a"), text("b"), text("c")]
    assert decode_hits(5.0, tests) == {tests[0].key, tests[2].key}
    assert decode_hits(0.0, tests) == set()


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
    with pytest.raises(UpstreamError):
        await _repo(exc).text_hits(["0" * 24], [text("aws")])


async def test_text_hits_needs_ids_and_tests() -> None:
    repo = _repo(ServerSelectionTimeoutError("never called"))
    assert await repo.text_hits([], [text("aws")]) == {}
    assert await repo.text_hits(["0" * 24], []) == {}
