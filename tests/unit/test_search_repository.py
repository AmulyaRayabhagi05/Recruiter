"""The query builders, checked offline. What Atlas does with them is tested in
tests/integration/test_search_repository.py."""

from typing import Any

import pytest
from bson import ObjectId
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
from app.repositories.indexes import (
    KB_SYNONYM_MAPPING,
    RESUME_SEARCH_INDEX,
    RESUME_VECTOR_INDEX,
)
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
    place_stage,
    score_operator,
    search_stage,
    skill_clause,
    text_hits_stage,
    to_facets,
    to_highlight,
    to_row,
    vector_filter,
    vector_stage,
)
from app.services.match_score import (
    Asked,
    Concept,
    among,
    has,
    score_clauses,
    strength,
    text,
    years,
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


def test_counting_leaves_out_score_clauses_only_when_a_filter_decides_the_matches() -> None:
    filtered = SearchPlan(text="aws", scoring=SCORED)
    counted = facet_stage(filtered)["$searchMeta"]["facet"]["operator"]["compound"]
    assert "should" not in counted and counted["filter"] == compound(filtered)["compound"]["filter"]
    only_scored = SearchPlan(scoring=SCORED)  # no filter: the clauses decide what matches
    assert facet_stage(only_scored)["$searchMeta"]["facet"]["operator"] == compound(only_scored)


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


OID = "6b2768cd4794439e4f78f47f"


def test_years_and_among_tests_become_operators() -> None:
    assert operator_of(years(5, None)) == {"range": {"path": "years_experience", "gte": 5}}
    assert operator_of(years(0, 2)) == {"range": {"path": "years_experience", "gte": 0, "lte": 2}}
    op = operator_of(among([OID]))
    assert op == {"in": {"path": "_id", "value": [ObjectId(OID)]}}


def test_places_filter_as_phrases_and_a_resume_can_be_excluded() -> None:
    plan = SearchPlan(places=["austin"], exclude_ids=[OID])
    body = compound(plan)["compound"]
    assert {"phrase": {"query": "austin", "path": "location"}} in flattened(body["filter"])
    assert body["mustNot"] == [{"in": {"path": "_id", "value": [ObjectId(OID)]}}]


def flattened(clauses: list[Any]) -> list[Any]:
    """The operators inside should/any-of wrappers, flattened."""
    found: list[Any] = []
    for c in clauses:
        inner = c.get("compound", {}).get("should")
        found += flattened(inner) if inner else [c]
    return found


@pytest.mark.parametrize(
    ("plan", "expected"),
    [
        (SearchPlan(), None),
        (SearchPlan(min_years=5), {"years_experience": {"$gte": 5}}),
        (SearchPlan(categories=["cloud"]), {"skill_categories": {"$in": ["cloud"]}}),
        (
            SearchPlan(min_years=1, max_years=3, cert_skills=["aws"]),
            {
                "$and": [
                    {"years_experience": {"$gte": 1, "$lte": 3}},
                    {"certifications.skills": {"$in": ["aws"]}},
                ]
            },
        ),
        # A certificate filter by exact name can't run in the vector index: left out.
        (SearchPlan(cert_skills=["aws"], cert_names=["cissp"]), None),
        (
            SearchPlan(required_skills=[SkillFilter(term="elm")]),
            {"$or": [{"unmapped_skills": {"$in": ["elm"]}}]},
        ),
    ],
)
def test_vector_filter_keeps_the_filters_the_vector_index_can_apply(
    plan: SearchPlan, expected: dict[str, Any] | None
) -> None:
    assert vector_filter(plan) == expected


def test_vector_filter_for_a_known_skill_tries_every_way_to_have_it() -> None:
    where = vector_filter(SearchPlan(required_skills=[SkillFilter(ids=["aws"], term="aws")]))
    assert where is not None and len(where["$or"]) == 4


def test_vector_stage_is_exact_and_filtered() -> None:
    stage = vector_stage([0.1, 0.2], SearchPlan(categories=["cloud"]), 50)["$vectorSearch"]
    assert stage["index"] == RESUME_VECTOR_INDEX and stage["exact"] is True
    assert stage["limit"] == 50 and stage["filter"] == {"skill_categories": {"$in": ["cloud"]}}
    assert "filter" not in vector_stage([0.1], SearchPlan(), 5)["$vectorSearch"]


def test_place_stage_scores_earlier_candidates_higher() -> None:
    should = place_stage(["new york", "new"])["$search"]["compound"]["should"]
    assert [c["compound"]["score"]["constant"]["value"] for c in should] == [2.0, 1.0]


class _Docs:
    def __init__(self, docs: list[dict[str, Any]]) -> None:
        self.docs = docs
        self.pipelines: list[Any] = []

    async def aggregate(self, pipeline: list[Any]) -> Any:
        self.pipelines.append(pipeline)

        async def gen() -> Any:
            for d in self.docs:
                yield d

        return gen()


async def test_closest_converts_atlas_scores_to_cosine() -> None:
    col = _Docs([{"_id": ObjectId(OID), "score": 0.9}])
    repo = MongoSearchRepository({"resumes": col})  # type: ignore[arg-type]
    [(rid, cos)] = await repo.closest([0.1], SearchPlan(), 10)
    assert rid == OID and cos == pytest.approx(0.8)


@pytest.mark.parametrize(
    ("docs", "place"),
    [([{"_id": 1, "score": 2.0}], "new york"), ([{"_id": 1, "score": 1.0}], "new"), ([], None)],
)
async def test_known_place_reads_the_top_bit(docs: list[dict[str, Any]], place: str | None) -> None:
    repo = MongoSearchRepository({"resumes": _Docs(docs)})  # type: ignore[arg-type]
    assert await repo.known_place(["new york", "new"]) == place
    assert await repo.known_place([]) is None


async def test_vector_failures_are_upstream_errors() -> None:
    with pytest.raises(UpstreamError):
        await _repo(OperationFailure("no vector index", code=8)).closest([0.1], SearchPlan(), 5)
