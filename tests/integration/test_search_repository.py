"""Keyword search against a real Atlas Search index (local Atlas)."""

import pytest
from pymongo.asynchronous.database import AsyncDatabase

from app.adapters.hash_embedder import HashEmbedder
from app.core.errors import InputValidationError
from app.models.resume import (
    Certification,
    Job,
    NewResume,
    ResumeSections,
    SpokenLanguage,
    TitleLevels,
)
from app.models.search import SearchFilters, SearchRequest, SimilarRequest, SortOrder
from app.repositories.indexes import (
    RESUME_SEARCH_INDEX,
    RESUME_VECTOR_INDEX,
    ensure_indexes,
    ensure_search_indexes,
    wait_until_searchable,
)
from app.repositories.mongo import Document
from app.repositories.resume_repository import MongoResumeRepository
from app.repositories.search_repository import MongoSearchRepository
from app.repositories.skill_repository import MongoKbCandidateRepository, MongoSkillRepository
from app.services.kb_core import core_skills
from app.services.kb_service import KbService
from app.services.resume_text import embedding_text
from app.services.search_service import SearchService
from app.services.suggest_service import SuggestService, Vocabulary
from tests.integration.conftest import SEARCH_WAIT_S

EMBEDDER = HashEmbedder(8)


def resume(name: str, **fields: object) -> NewResume:
    return NewResume.model_validate({"name": name, **fields})


PEOPLE = [
    resume(
        "Ada Direct",
        location="Austin, TX",
        years_experience=8,
        skills=["kubernetes", "aws", "python"],
        skill_ancestors=["devops", "cloud"],
        skill_categories=["cloud", "devops", "programming"],
        # Evidence as tagging computes it: Kubernetes and AWS appear in the experience text.
        evidenced_skills=["kubernetes", "aws"],
        evidenced_ancestors=["devops", "cloud"],
        category_strength={"cloud": 2, "devops": 1},
        jobs=[Job(company="Acme Corp", title="Platform Engineer")],
        titles=TitleLevels(now="Platform Engineer", now_categories=["devops"]),
        languages=[SpokenLanguage(language="English"), SpokenLanguage(language="Spanish")],
        sections=ResumeSections(experience="Ran Kubernetes clusters on AWS for a fintech."),
    ),
    resume(
        "Ben Implied",
        location="Boston, MA",
        years_experience=3,
        skills=["aws-lambda"],
        skill_ancestors=["aws", "cloud"],
        skill_categories=["cloud"],
        evidenced_skills=["aws-lambda"],
        evidenced_ancestors=["aws", "cloud"],
        category_strength={"cloud": 1},
        jobs=[Job(company="Beta LLC", title="Backend Developer")],
        titles=TitleLevels(now="Backend Developer"),
        languages=[SpokenLanguage(language="English")],
        sections=ResumeSections(experience="Built serverless functions with Lambda."),
    ),
    resume(
        "Cy Certified",
        years_experience=12,
        skills=["java"],
        skill_categories=["programming"],
        unmapped_skills=["quarkus"],
        certifications=[Certification(name="AWS Certified Developer", skills=["aws"])],
        jobs=[
            Job(company="Acme Corp", title="Java Developer"),
            Job(company="Uni", title="Scripting Intern"),
        ],
        titles=TitleLevels(now="Java Developer", before="Scripting Intern"),
        sections=ResumeSections(skills="Java, Quarkus", other="Pythn scripts"),
    ),
]


@pytest.fixture
async def service(db: AsyncDatabase[Document]) -> SearchService:
    await ensure_indexes(db)
    skills = MongoSkillRepository(db)
    await skills.replace_all(list(core_skills().values()))
    await skills.save_synonyms(list(core_skills().values()))
    resumes = MongoResumeRepository(db)
    # Fake vectors (8 numbers, no meaning): enough to prove the vector index, the pool and
    # the meaning clauses work with Atlas; meaning quality is measured on real vectors.
    vectors = await EMBEDDER.embed([embedding_text(p) for p in PEOPLE])
    await resumes.insert_many(PEOPLE, vectors, EMBEDDER.name)
    assert await ensure_search_indexes(db, EMBEDDER.dim) == [
        RESUME_SEARCH_INDEX,
        RESUME_VECTOR_INDEX,
    ]
    await wait_until_searchable(db, len(PEOPLE), SEARCH_WAIT_S)
    kb = KbService(skills, MongoKbCandidateRepository(db), resumes)
    return SearchService(MongoSearchRepository(db), kb, EMBEDDER, resumes)


async def names(service: SearchService, **request: object) -> list[str]:
    page = await service.keyword(SearchRequest.model_validate(request))
    return [h.name for h in page.items]


async def test_kb_synonyms_ranking_and_explanations(service: SearchService) -> None:
    page = await service.keyword(SearchRequest(q="k8s"))  # alias of kubernetes
    assert [h.name for h in page.items] == ["Ada Direct"]
    hit = page.items[0]
    assert hit.match and hit.match.total == 100
    assert hit.highlights[0].section == "experience" and "Kubernetes" in hit.highlights[0].hits

    # ATS rule: used at work beats implied by work (Lambda) beats only certified.
    aws = await service.keyword(SearchRequest(q="aws"))
    assert [h.name for h in aws.items] == ["Ada Direct", "Ben Implied", "Cy Certified"]
    assert [h.match.total for h in aws.items if h.match] == [100, 75, 50]
    assert aws.total == 3 and aws.understood.skills == ["aws"]

    typo = await service.keyword(SearchRequest(q="pythn"))  # fuzzy text, one edit away
    assert [h.name for h in typo.items] == ["Cy Certified"]


async def test_filters_are_exact_and_case_insensitive(service: SearchService) -> None:
    def f(**filters: object) -> SearchFilters:
        return SearchFilters.model_validate(filters)

    # Browsing is newest first; these were inserted together, so compare as sets.
    acme = await names(service, filters=f(companies=["ACME CORP"]))
    assert sorted(acme) == ["Ada Direct", "Cy Certified"]
    assert await names(service, filters=f(companies=["Acme"])) == []  # exact, not partial
    assert await names(service, filters=f(titles=["backend developer"])) == ["Ben Implied"]
    assert await names(service, filters=f(locations=["austin, tx"])) == ["Ada Direct"]
    assert await names(service, filters=f(languages=["english", "spanish"])) == ["Ada Direct"]
    by_cert_skill = await names(service, filters=f(certifications=["Amazon Web Services"]))
    assert by_cert_skill == ["Cy Certified"]
    assert await names(service, filters=f(certifications=["aws certified developer"])) == [
        "Cy Certified"
    ]
    assert await names(service, filters=f(min_years=5, max_years=10)) == ["Ada Direct"]
    # Browsing a category ranks by fit: two cloud skills used at work beat one.
    assert await names(service, filters=f(categories=["Cloud"])) == ["Ada Direct", "Ben Implied"]
    assert await names(service, filters=f(skills=["quarkus"])) == ["Cy Certified"]  # unmapped
    # Required skill met three ways, ranked by evidence like the query above.
    assert await names(service, filters=f(skills=["AWS"])) == [
        "Ada Direct",
        "Ben Implied",
        "Cy Certified",
    ]


async def test_sorting_facets_and_paging(service: SearchService) -> None:
    by_years = await names(service, sort=SortOrder.EXPERIENCE)
    assert by_years == ["Cy Certified", "Ada Direct", "Ben Implied"]

    first = await service.keyword(SearchRequest(limit=2))
    assert first.total == 3 and first.next_cursor
    assert first.facets is not None
    categories = {(b.value, b.count) for b in first.facets.categories}
    assert categories >= {("cloud", 2), ("programming", 2)}
    assert ("acme corp", 2) in {(b.value, b.count) for b in first.facets.companies}
    second = await service.keyword(SearchRequest(limit=2, cursor=first.next_cursor))
    seen = [h.id for h in first.items + second.items]
    assert len(set(seen)) == 3 and second.next_cursor is None and second.facets is None

    with pytest.raises(InputValidationError):
        await service.keyword(SearchRequest(cursor="forged-token"))


async def test_search_index_is_updated_only_when_it_changes(db: AsyncDatabase[Document]) -> None:
    await ensure_indexes(db)
    assert await ensure_search_indexes(db) == [RESUME_SEARCH_INDEX, RESUME_VECTOR_INDEX]
    assert await ensure_search_indexes(db) == []  # Atlas' echoed defaults don't count
    stored = {ix["name"]: ix async for ix in await db.resumes.list_search_indexes()}
    assert stored[RESUME_SEARCH_INDEX]["latestDefinition"]["mappings"]["dynamic"] is False
    assert stored[RESUME_VECTOR_INDEX]["type"] == "vectorSearch"


@pytest.mark.parametrize(
    "request_",
    [
        SearchRequest(q="aws"),
        SearchRequest(q="kubernetes fintech"),
        SearchRequest(q="java developer"),
        SearchRequest(q="intern"),  # Cy's previous title: 70% title credit
        SearchRequest(filters=SearchFilters(categories=["cloud"], min_years=2)),
        SearchRequest(q="lambda", filters=SearchFilters(skills=["aws"])),
    ],
)
async def test_engine_score_is_the_explained_match(
    service: SearchService, request_: SearchRequest, caplog: pytest.LogCaptureFixture
) -> None:
    page = await service.keyword(request_)
    totals = [h.match.total for h in page.items if h.match]
    assert totals and totals == sorted(totals, reverse=True)
    assert "search.score_drift" not in caplog.messages


async def test_title_recency_and_min_match(service: SearchService) -> None:
    page = await service.keyword(SearchRequest(q="developer"))
    by_name = {h.name: h.match.title for h in page.items if h.match}
    assert by_name["Ben Implied"] == 100 and by_name["Cy Certified"] == 100
    older = await service.keyword(SearchRequest(q="developer intern"))
    cy = next(h for h in older.items if h.name == "Cy Certified")
    assert cy.match and cy.match.title == 85  # developer now (1.0), intern before (0.7)

    strong = await service.keyword(SearchRequest(q="aws", min_match=60))
    assert [h.name for h in strong.items] == ["Ada Direct", "Ben Implied"]


# --- NLP and similar resumes (vector index + phrases) ---


async def test_nlp_phrases_filter_and_meaning_scores(service: SearchService) -> None:
    page = await service.nlp(SearchRequest(q="senior platform engineer in Austin, 5+ years"))
    assert [h.name for h in page.items] == ["Ada Direct"]
    u = page.understood
    assert (u.locations, u.min_years, u.seniority, u.meaning) == (["austin"], 5, "senior", True)
    match = page.items[0].match
    assert match and match.requirements == 100 and match.meaning is not None

    certified = await service.nlp(SearchRequest(q="aws certified"))
    assert [h.name for h in certified.items] == ["Cy Certified"]
    assert certified.understood.certifications == ["aws"]

    fintech = await service.nlp(SearchRequest(q="kubernetes in fintech"))
    assert fintech.understood.locations == [] and "fintech" in fintech.understood.words


@pytest.mark.parametrize("q", ["aws", "senior developer", "java developer in austin", "intern"])
async def test_nlp_engine_score_is_the_explained_match(
    service: SearchService, q: str, caplog: pytest.LogCaptureFixture
) -> None:
    page = await service.nlp(SearchRequest(q=q))
    totals = [h.match.total for h in page.items if h.match]
    assert totals == sorted(totals, reverse=True)
    assert "search.score_drift" not in caplog.messages


async def test_similar_never_returns_the_resume_itself(
    service: SearchService, db: AsyncDatabase[Document], caplog: pytest.LogCaptureFixture
) -> None:
    ada = await db.resumes.find_one({"name": "Ada Direct"}, {"_id": 1})
    assert ada is not None
    page = await service.similar(str(ada["_id"]), SimilarRequest())
    names = [h.name for h in page.items]
    assert "Ada Direct" not in names and len(names) == len(PEOPLE) - 1
    assert page.understood.meaning and page.understood.skills == ["kubernetes", "aws"]
    assert "search.score_drift" not in caplog.messages
    narrowed = await service.similar(
        str(ada["_id"]), SimilarRequest(filters=SearchFilters(min_years=10))
    )
    assert [h.name for h in narrowed.items] == ["Cy Certified"]


async def test_search_box_suggestions_come_from_the_resumes(
    service: SearchService, db: AsyncDatabase[Document]
) -> None:
    repo = MongoSearchRepository(db)
    vocabulary = await repo.vocabulary()
    assert {(b.value, b.count) for b in vocabulary["skill"]} >= {("aws", 1), ("kubernetes", 1)}
    assert [b.value for b in vocabulary["title"]][:1] and "java developer" in {
        b.value for b in vocabulary["title"]
    }
    assert {b.value for b in vocabulary["location"]} == {"austin, tx", "boston, ma"}
    suggest = SuggestService(repo, MongoSkillRepository(db), Vocabulary())
    # Skill ids come back as their KB names; titles and places as stored (lower case).
    assert [s.text for s in await suggest.suggest("kube")] == ["Kubernetes"]
    assert [s.text for s in await suggest.suggest("senior java dev")] == ["senior java developer"]
    assert [s.text for s in await suggest.suggest("bost")] == ["boston, ma"]
