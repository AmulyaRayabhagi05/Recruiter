import pytest

from app.adapters.hash_embedder import HashEmbedder
from app.core.errors import InputValidationError, NotFoundError
from app.core.limits import MAX_HIGHLIGHTS
from app.models.posting import MatchRequest, Requirements
from app.models.resume import TitleLevels
from app.models.search import (
    MatchVia,
    SearchFilters,
    SearchRequest,
    SimilarRequest,
    SortOrder,
    TestKind,
)
from app.services.kb_core import core_skills
from app.services.kb_service import KbService
from app.services.search_service import (
    SearchService,
    exact,
    job_concepts,
    meaningful,
    query_concepts,
    query_plan,
    role_categories,
)
from tests.fakes.fake_resume_repository import FakeResumeRepository, new_resume
from tests.fakes.fake_search_repository import FakeSearchRepository, highlight, row
from tests.fakes.fake_skill_repository import FakeKbCandidateRepository, FakeSkillRepository


@pytest.fixture
def repo() -> FakeSearchRepository:
    return FakeSearchRepository([row(i) for i in range(1, 6)])


@pytest.fixture
def service(repo: FakeSearchRepository) -> SearchService:
    kb = KbService(FakeSkillRepository(), FakeKbCandidateRepository(), FakeResumeRepository())
    return SearchService(repo, kb, HashEmbedder(8), FakeResumeRepository())


def test_helpers() -> None:
    assert exact([" Acme Corp "]) == ["acme corp"]
    assert meaningful(["python", "and", "with", "fintech"]) == ["python", "fintech"]


def test_conversational_filler_and_its_typos_are_not_search_terms() -> None:
    # The user's query from the UI: only the real terms may count (and show as missing).
    words = [
        "i",
        "want",
        "someone",
        "experinece",
        "maybe",
        "looking",
        "people",
        "worked",
        "rag",
        "mcp",
    ]
    assert meaningful(words) == ["rag", "mcp"]
    # Asking for results is not a search term either (the user saw "give" listed as missing).
    asking = [
        *("give", "me", "all", "the", "python", "developers", "who"),
        *("have", "worked", "with", "aws", "before"),
    ]
    assert meaningful(asking) == ["python", "developers", "aws"]
    assert meaningful(["profiler", "providers", "matcher"]) == ["profiler", "providers", "matcher"]
    # Real words that only look like filler stay; so do short words and languages.
    assert meaningful(["experiment", "go", "r", "somone", "lookin"]) == ["experiment", "go", "r"]


async def test_query_is_read_through_the_kb(
    service: SearchService, repo: FakeSearchRepository
) -> None:
    page = await service.keyword(SearchRequest(q="Python and K8s for fintech"))
    assert page.understood.skills == ["python", "kubernetes"]
    assert page.understood.words == ["fintech"]  # stopwords dropped
    plan = repo.plans[0]
    assert plan.text == "python k8s fintech"
    assert plan.skills == ["python", "kubernetes"]
    assert plan.sort is SortOrder.RELEVANCE


async def test_filters_resolve_through_the_kb(
    service: SearchService, repo: FakeSearchRepository
) -> None:
    filters = SearchFilters(
        skills=["Amazon Web Services", "databricks"],
        categories=["Cloud", "Nonsense"],
        companies=["ACME Corp"],
        titles=["Data Engineer"],
        locations=["Austin, TX"],
        certifications=["AWS", "Some Exact Cert"],
        languages=["English"],
        min_years=2,
        max_years=10,
    )
    await service.keyword(SearchRequest(filters=filters, sort=SortOrder.EXPERIENCE))
    plan = repo.plans[0]
    assert [(s.ids, s.term) for s in plan.required_skills] == [
        (["aws"], "amazon web services"),
        ([], "databricks"),  # not in the KB: matched on unmapped skills
    ]
    # Required skills are scored by the match-% clauses (best way first), not just filtered.
    assert {c.via for c in plan.scoring if c.item == 0} >= {MatchVia.SKILL, MatchVia.PARENT}
    assert plan.categories == ["cloud", "nonsense"]
    assert plan.companies == ["acme corp"] and plan.titles == ["data engineer"]
    assert plan.locations == ["austin, tx"] and plan.languages == ["english"]
    assert plan.cert_skills == ["aws"] and plan.cert_names == ["some exact cert"]
    assert (plan.min_years, plan.max_years, plan.sort) == (2, 10, SortOrder.EXPERIENCE)
    assert plan.text is None


async def test_first_page_has_counts_and_a_cursor(
    service: SearchService, repo: FakeSearchRepository
) -> None:
    page = await service.keyword(SearchRequest(limit=2))
    assert [h.name for h in page.items] == ["Person 1", "Person 2"]
    assert repo.calls == [(3, None)]  # one extra row to know there's more
    assert page.next_cursor == "tok2"
    assert page.total == 5 and page.facets and page.facets.categories[0].count == 5
    assert page.items[0].match is None  # browsing: nothing to score against


async def test_later_pages_skip_counts_and_the_last_has_no_cursor(
    service: SearchService, repo: FakeSearchRepository
) -> None:
    page = await service.keyword(SearchRequest(limit=2, cursor="tok4"))
    assert [h.name for h in page.items] == ["Person 5"]
    assert page.next_cursor is None
    assert page.total is None and page.facets is None and repo.facet_calls == 0


async def test_hits_carry_match_and_a_few_highlights(repo: FakeSearchRepository) -> None:
    hits = [highlight("experience", "Python")] * (MAX_HIGHLIGHTS + 2)
    repo.rows = [row(1, skills=["python"], evidenced_skills=["python"], highlights=hits)]
    kb = KbService(FakeSkillRepository(), FakeKbCandidateRepository(), FakeResumeRepository())
    page = await SearchService(repo, kb, HashEmbedder(8), FakeResumeRepository()).keyword(
        SearchRequest(q="python fintech")
    )
    hit = page.items[0]
    assert len(hit.highlights) == MAX_HIGHLIGHTS
    assert hit.match is not None and hit.match.missing == ["fintech"]
    # skills 100 (used at work), keywords 0, title 0 (no jobs): (40 + 0 + 0) / 70
    assert (hit.match.skills, hit.match.keywords, hit.match.total) == (100, 0, 57)
    assert "skill_ancestors" not in hit.model_dump()  # internal fields stay internal


async def test_filter_skills_count_toward_the_match(
    service: SearchService, repo: FakeSearchRepository
) -> None:
    repo.rows = [
        row(1, evidenced_ancestors=["aws"]),
        row(2, unmapped_skills=["databricks"], highlights=[highlight("projects", "Databricks")]),
        row(3, skills=["aws"], unmapped_skills=["databricks"]),
    ]
    page = await service.keyword(SearchRequest(filters=SearchFilters(skills=["aws", "databricks"])))
    scores = {h.name: h.match.skills if h.match else None for h in page.items}
    # used in a project 1.0 / implied 0.75 / only listed 0, shown highest first
    assert list(scores.items()) == [("Person 2", 50), ("Person 1", 38), ("Person 3", 0)]
    assert page.items[1].match and page.items[1].match.matched[0].term == "AWS"


def test_query_plan_keeps_query_skills_for_matching() -> None:
    skills = core_skills()
    request = SearchRequest(q="the cloud", filters=SearchFilters(skills=["python"]))
    known = {"python": skills["python"]}
    plan = query_plan(request.q, request.filters, request.sort, [skills["cloud"]], known)
    assert plan.text == "cloud" and plan.skills == ["cloud"]  # required skills are filters


async def test_relevance_is_match_order_across_pages(
    service: SearchService, repo: FakeSearchRepository
) -> None:
    # Weakest first as stored; the engine (faked) orders by the match-% clauses.
    repo.rows = [
        row(1, skills=["aws"]),
        row(2, cert_skills=["aws"]),
        row(3, evidenced_ancestors=["aws"]),
        row(4, evidenced_skills=["aws"]),
    ]
    request = SearchRequest(q="aws", limit=2)
    first = await service.keyword(request)
    second = await service.keyword(request.model_copy(update={"cursor": first.next_cursor}))
    totals = [h.match.total for h in first.items + second.items if h.match]
    assert totals == [100, 75, 50, 0] and second.next_cursor is None
    assert repo.plans[0].scoring  # the engine scored by the clauses
    assert len(repo.text_checks) == 2  # one text check per page, for the page only


async def test_text_checks_explain_words_and_unknown_skills(
    service: SearchService, repo: FakeSearchRepository
) -> None:
    repo.rows = [
        row(1, highlights=[highlight("summary", "fintech")]),
        row(2, unmapped_skills=["databricks"], highlights=[highlight("experience", "databricks")]),
        row(
            3, highlights=[highlight("experience", "fintech"), highlight("projects", "databricks")]
        ),
    ]
    request = SearchRequest(q="fintech", filters=SearchFilters(skills=["databricks"]), limit=5)
    page = await service.keyword(request)
    # Person 3: the word and the unknown skill used at work: skills 40 + keywords 20 + half
    # the title 10 (the word in the work, no title) = 65 of 70: 93. Person 2: 40 of 70.
    # Person 1: the word only in the summary, half the keywords: 10 of 70.
    assert [(h.name, h.match.total) for h in page.items if h.match] == [
        ("Person 3", 93),
        ("Person 2", 57),
        ("Person 1", 14),
    ]
    assert page.items[0].highlights  # from the page's text check


async def test_min_match_stops_at_the_first_result_below_it(
    service: SearchService, repo: FakeSearchRepository
) -> None:
    repo.rows = [row(i, evidenced_skills=["aws"] if i < 4 else []) for i in range(1, 7)]
    request = SearchRequest(q="aws", limit=2, min_match=50)
    first = await service.keyword(request)
    assert [h.match.total for h in first.items if h.match] == [100, 100] and first.next_cursor
    second = await service.keyword(request.model_copy(update={"cursor": first.next_cursor}))
    assert [h.match.total for h in second.items if h.match] == [100]
    assert second.next_cursor is None  # the rest are below 50


@pytest.mark.parametrize(
    "request_",
    [
        SearchRequest(min_match=50),  # nothing to score against
        SearchRequest(q="aws", min_match=50, sort=SortOrder.NEWEST),
    ],
)
async def test_min_match_needs_a_score(service: SearchService, request_: SearchRequest) -> None:
    with pytest.raises(InputValidationError):
        await service.keyword(request_)


async def test_score_drift_is_logged(
    service: SearchService, repo: FakeSearchRepository, caplog: pytest.LogCaptureFixture
) -> None:
    repo.rows = [row(1, evidenced_skills=["aws"], score=40.0)]  # engine says 40, clauses 100
    await service.keyword(SearchRequest(q="aws"))
    assert "search.score_drift" in caplog.messages


# --- NLP search ---


def _service(
    repo: FakeSearchRepository, resumes: FakeResumeRepository, **settings: int
) -> SearchService:
    kb = KbService(FakeSkillRepository(), FakeKbCandidateRepository(), resumes)
    return SearchService(repo, kb, HashEmbedder(8), resumes, **settings)


async def test_nlp_reads_years_places_certs_and_seniority() -> None:
    repo = FakeSearchRepository([row(1)], places={"austin"})
    service = _service(repo, FakeResumeRepository())
    page = await service.nlp(
        SearchRequest(q="Senior AWS certified python engineer in Austin, 5+ years")
    )
    u = page.understood
    assert (u.min_years, u.max_years, u.locations, u.certifications) == (
        5,
        None,
        ["austin"],
        ["aws"],
    )
    assert (u.seniority, u.skills, u.words, u.meaning) == (
        "senior",
        ["aws", "python"],
        ["engineer"],
        True,
    )
    plan = repo.plans[0]
    assert plan.places == ["austin"] and plan.min_years == 5 and plan.cert_skills == ["aws"]
    assert plan.text == "aws python engineer"  # the phrases read are not words to match
    # A years filter was read, so "senior" scores titles only (the filter decides years).
    assert not any(t.kind is TestKind.YEARS for c in plan.scoring for t in c.must)
    assert repo.vectors  # the query's meaning was looked up


async def test_nlp_seniority_alone_scores_years_and_hides_no_one() -> None:
    repo = FakeSearchRepository([row(1, years_experience=1.0), row(2, years_experience=9.0)])
    page = await _service(repo, FakeResumeRepository()).nlp(SearchRequest(q="senior"))
    plan = repo.plans[0]
    assert plan.min_years is None and plan.text is None  # nobody filtered out
    assert [h.years_experience for h in page.items] == [9.0, 1.0]  # the senior one first
    assert page.items[0].match and page.items[0].match.experience == 100


async def test_nlp_in_a_word_that_is_no_place_stays_a_word() -> None:
    repo = FakeSearchRepository([row(1)], places={"austin"})
    page = await _service(repo, FakeResumeRepository()).nlp(
        SearchRequest(q="kubernetes in fintech")
    )
    assert page.understood.locations == [] and page.understood.words == ["fintech"]
    assert repo.plans[0].places == []


async def test_keyword_reads_a_place_with_no_in_as_the_location_filter() -> None:
    repo = FakeSearchRepository([row(1)], places={"austin tx", "austin", "new york"})
    page = await _service(repo, FakeResumeRepository()).keyword(
        SearchRequest(q="python developer Austin, TX")
    )
    u = page.understood
    assert (u.skills, u.words, u.locations) == (["python"], ["developer"], ["austin tx"])
    plan = repo.plans[0]
    # The place filters; it is no longer a word the resume text must hold.
    assert plan.places == ["austin tx"] and plan.text == "python developer"
    page = await _service(repo, FakeResumeRepository()).keyword(SearchRequest(q="new york"))
    assert page.understood.locations == ["new york"] and repo.plans[-1].text is None


async def test_keyword_words_that_are_no_place_stay_words() -> None:
    repo = FakeSearchRepository([row(1)], places={"new", "co"})
    service = _service(repo, FakeResumeRepository())
    # "new" and "co" alone are ordinary words, even though "New York" and "CO" are places.
    page = await service.keyword(SearchRequest(q="new grad co founder"))
    assert page.understood.locations == [] and page.understood.words == [
        "new",
        "grad",
        "co",
        "founder",
    ]
    page = await service.keyword(SearchRequest(q="fintech"))
    assert page.understood.locations == [] and repo.plans[-1].text == "fintech"


async def test_nlp_explicit_years_win_and_unknown_certs_are_words() -> None:
    repo = FakeSearchRepository([row(1)])
    request = SearchRequest(q="cissp certified 2+ years", filters=SearchFilters(max_years=8))
    page = await _service(repo, FakeResumeRepository()).nlp(request)
    assert (page.understood.min_years, page.understood.max_years) == (None, 8)
    assert page.understood.certifications == [] and page.understood.words == ["cissp"]


async def test_nlp_meaning_ranks_closer_resumes_higher() -> None:
    near, far = row(1), row(2)
    repo = FakeSearchRepository([far, near], nearest=[(near.id, 0.85), (far.id, 0.6)])
    page = await _service(repo, FakeResumeRepository()).nlp(SearchRequest(q="platform engineer"))
    assert [h.id for h in page.items] == [near.id, far.id]
    first = page.items[0].match
    assert first and first.meaning == 100 and page.items[1].match.meaning == 0  # type: ignore[union-attr]


async def test_nlp_meaning_pool_is_a_setting() -> None:
    rows = [row(1), row(2), row(3)]
    nearest = [(rows[0].id, 0.85), (rows[1].id, 0.80), (rows[2].id, 0.79)]

    async def meaning(**settings: int) -> dict[str, int]:
        repo = FakeSearchRepository(rows, nearest=nearest)
        page = await _service(repo, FakeResumeRepository(), **settings).nlp(SearchRequest(q="x"))
        return {h.id: h.match.meaning for h in page.items if h.match and h.match.meaning}

    assert len(await meaning()) == 3  # the default pool holds all three
    assert await meaning(pool=2) == {rows[0].id: 100}  # the pool's edge is the new floor


async def test_nlp_with_only_filters_has_no_meaning() -> None:
    repo = FakeSearchRepository([row(1)])
    page = await _service(repo, FakeResumeRepository()).nlp(SearchRequest(q="5+ years"))
    assert page.understood.meaning is False and not repo.vectors


# --- similar resumes ---


async def _source(resumes: FakeResumeRepository) -> str:
    source = new_resume(
        evidenced_skills=["python", "aws"],
        years_experience=6.0,
        titles=TitleLevels(now="Data Engineer"),
    )
    [rid] = await resumes.insert_many([source], [[1.0, 0.0]], "hash-8")
    return rid


async def test_similar_scores_skills_years_title_and_meaning_never_itself() -> None:
    resumes = FakeResumeRepository()
    rid = await _source(resumes)
    alike = row(
        2,
        evidenced_skills=["python", "aws"],
        years_experience=5.0,
        titles=TitleLevels(now="Data Engineer"),
        highlights=[highlight("x", "data", "engineer")],
    )
    other = row(3, evidenced_skills=["java"], years_experience=20.0)
    itself = row(1).model_copy(update={"id": rid})
    repo = FakeSearchRepository(
        [other, itself, alike], nearest=[(rid, 1.0), (alike.id, 0.95), (other.id, 0.7)]
    )
    page = await _service(repo, resumes).similar(rid, SimilarRequest())
    assert [h.id for h in page.items] == [alike.id, other.id]  # not the resume itself
    assert repo.plans[0].exclude_ids == [rid]
    assert page.understood.skills == ["python", "aws"] and page.understood.words == [
        "data",
        "engineer",
    ]
    best = page.items[0].match
    assert best and (best.skills, best.experience, best.meaning) == (100, 100, 100)
    assert page.total is None and page.facets is None  # no counts for a few similar people


async def test_similar_without_a_vector_skips_meaning() -> None:
    resumes = FakeResumeRepository()
    [rid] = await resumes.insert_many([new_resume(evidenced_skills=["python"])])
    repo = FakeSearchRepository([row(2, evidenced_skills=["python"])])
    page = await _service(repo, resumes).similar(rid, SimilarRequest(limit=1))
    assert page.understood.meaning is False and not repo.vectors
    assert page.items[0].match and page.items[0].match.meaning is None


async def test_similar_to_a_missing_resume_is_not_found() -> None:
    with pytest.raises(NotFoundError):
        await _service(FakeSearchRepository(), FakeResumeRepository()).similar(
            "f" * 24, SimilarRequest()
        )


def test_a_category_naming_the_role_is_judged_in_titles_not_skills() -> None:
    core = core_skills()
    data, security, python = core["data"], core["security"], core["python"]
    # "data scientist": data names the role; "data and python": data is a skill area.
    assert role_categories([data], "senior data scientist") == ["data"]
    assert role_categories([security], "Security Engineer in Austin") == ["security"]
    assert role_categories([data, python], "data and python") == []
    assert role_categories([python], "python developer") == []  # skills, not categories
    concepts = query_concepts([data, python], ["data"])
    assert [c.skill for c in concepts] == ["python"]


async def test_a_job_ranks_by_required_skills_first_and_never_lists_nice_to_haves_missing(
    repo: FakeSearchRepository,
) -> None:
    repo.rows = [
        row(1, skills=["kafka"], evidenced_skills=["kafka"]),
        row(2, skills=["python"], evidenced_skills=["python"]),
        row(3, skills=["python", "kafka"], evidenced_skills=["python", "kafka"]),
    ]
    kb = KbService(FakeSkillRepository(), FakeKbCandidateRepository(), FakeResumeRepository())
    service = SearchService(repo, kb, HashEmbedder(8), FakeResumeRepository())
    r = Requirements(
        title="Senior Data Engineer",
        min_years=5,
        skills=["Python"],
        nice_to_have=["kafka", "python"],  # a nice-to-have that is also required counts once
        locations=["Austin"],
        certifications=["AWS"],
    )
    page = await service.job(MatchRequest(requirements=r))
    assert [h.id for h in page.items] == [row(3).id, row(2).id, row(1).id]
    best, second, last = (h.match for h in page.items)
    assert best and second and last
    assert second.missing == [] and last.missing == ["Python"]
    assert [t.skill for t in best.matched if t.preferred] == ["kafka"]
    plan = repo.plans[0]
    # places and certificates filter; years only score (a band, not a filter)
    assert (plan.places, plan.cert_skills, plan.min_years, plan.text) == (
        ["austin"],
        ["aws"],
        None,
        None,
    )
    u = page.understood
    assert (u.skills, u.min_years, u.locations, u.certifications) == (
        ["python"],
        5,
        ["austin"],
        ["aws"],
    )
    assert u.words == ["senior", "data", "engineer"] and u.meaning


async def test_an_empty_job_browses_and_unknown_skills_stay_as_written(
    service: SearchService,
) -> None:
    page = await service.job(MatchRequest(requirements=Requirements()))
    assert page.understood.skills == [] and page.items[0].match is None
    known = await KbService(
        FakeSkillRepository(), FakeKbCandidateRepository(), FakeResumeRepository()
    ).lookup(["data"])
    concepts = job_concepts(["Zig Lang", "data", "zig lang"], known)
    assert [(c.term, c.skill, c.category) for c in concepts] == [
        ("zig lang", None, False),
        (known["data"].name, "data", True),
    ]
