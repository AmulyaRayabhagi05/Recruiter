import pytest

from app.core.errors import InputValidationError
from app.core.limits import MAX_HIGHLIGHTS, RANK_WINDOW
from app.models.search import SearchFilters, SearchRequest, SortOrder
from app.services.kb_core import core_skills
from app.services.kb_service import KbService
from app.services.search_service import SearchService, exact, meaningful, query_plan
from tests.fakes.fake_resume_repository import FakeResumeRepository
from tests.fakes.fake_search_repository import FakeSearchRepository, highlight, row
from tests.fakes.fake_skill_repository import FakeKbCandidateRepository, FakeSkillRepository


@pytest.fixture
def repo() -> FakeSearchRepository:
    return FakeSearchRepository([row(i) for i in range(1, 6)])


@pytest.fixture
def service(repo: FakeSearchRepository) -> SearchService:
    kb = KbService(FakeSkillRepository(), FakeKbCandidateRepository(), FakeResumeRepository())
    return SearchService(repo, kb)


def test_helpers() -> None:
    assert exact([" Acme Corp "]) == ["acme corp"]
    assert meaningful(["python", "and", "with", "fintech"]) == ["python", "fintech"]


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
    assert plan.skills == ["aws"]  # required skills also rank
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
    page = await SearchService(repo, kb).keyword(SearchRequest(q="python fintech"))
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


def test_query_plan_ranks_query_categories_and_required_skills() -> None:
    skills = core_skills()
    request = SearchRequest(q="the cloud", filters=SearchFilters(skills=["python"]))
    plan = query_plan(request, [skills["cloud"]], {"python": skills["python"]})
    assert plan.text == "cloud" and plan.rank_categories == ["cloud"]
    assert plan.skills == ["cloud", "python"]


async def test_relevance_results_are_ordered_by_match_across_pages(
    service: SearchService, repo: FakeSearchRepository
) -> None:
    # The engine returns them weakest first; the recruiter sees the best % first.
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
    assert totals == [100, 75, 50, 0] and first.ranked_top == RANK_WINDOW
    assert first.next_cursor == "m2" and second.next_cursor is None
    assert repo.calls == [(RANK_WINDOW, None)] * 2  # same window, scored the same way


async def test_other_sorts_and_bad_rank_cursors(
    service: SearchService, repo: FakeSearchRepository
) -> None:
    by_years = await service.keyword(SearchRequest(q="aws", sort=SortOrder.EXPERIENCE))
    assert by_years.ranked_top is None and repo.calls == [(21, None)]
    for cursor in ("tok1", "m", f"m{RANK_WINDOW + 1}"):
        with pytest.raises(InputValidationError):
            await service.keyword(SearchRequest(q="aws", cursor=cursor))
