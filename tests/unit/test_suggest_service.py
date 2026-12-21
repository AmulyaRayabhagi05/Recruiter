import asyncio

import pytest

from app.core.errors import UpstreamError
from app.core.limits import MAX_SUGGESTIONS
from app.models.resume import TitleLevels
from app.models.search import FacetBucket, SuggestionKind
from app.services.suggest_service import SuggestService, Term, Vocabulary, complete
from tests.fakes.fake_search_repository import FakeSearchRepository, row
from tests.fakes.fake_skill_repository import FakeSkillRepository

SKILL, TITLE, PLACE = SuggestionKind.SKILL, SuggestionKind.TITLE, SuggestionKind.LOCATION
TERMS = [
    Term("Python", SKILL, 40),
    Term("PyTorch", SKILL, 90),
    Term("Apache Kafka", SKILL, 12),
    Term("data engineer", TITLE, 30),
    Term("data analyst", TITLE, 50),
    Term("austin, tx", PLACE, 20),
]


def texts(query: str, terms: list[Term] = TERMS) -> list[str]:
    return [s.text for s in complete(query, terms)]


def test_completes_the_last_word_commonest_first() -> None:
    assert texts("py") == ["PyTorch", "Python"]
    assert texts("senior py") == ["senior PyTorch", "senior Python"]


def test_a_word_inside_a_term_counts_after_terms_that_start_with_it() -> None:
    assert texts("kaf") == ["Apache Kafka"]
    terms = [*TERMS, Term("engineering manager", TITLE, 1)]
    assert texts("eng", terms) == ["engineering manager", "data engineer"]


def test_the_longest_run_of_last_words_wins() -> None:
    # "data eng" is completed together, not just "eng".
    assert texts("hire data eng") == ["hire data engineer"]
    assert texts("data") == ["data analyst", "data engineer"]


def test_nothing_for_short_finished_or_unknown_input() -> None:
    assert texts("") == [] and texts("   ") == []
    assert texts("p") == []  # one letter matches too much
    assert texts("python ") == []  # the word is finished
    assert texts("zzz") == []
    assert texts("python") == []  # already the whole term


def test_capped_and_without_repeats() -> None:
    many = [Term(f"skill {i}", SKILL, i) for i in range(20)] + [Term("Skill 19", TITLE, 1)]
    found = complete("ski", many)
    assert len(found) == MAX_SUGGESTIONS
    assert len({s.text.lower() for s in found}) == len(found)


async def test_service_names_skills_and_reuses_the_terms() -> None:
    rows = [
        row(
            1,
            skills=["kubernetes"],
            titles=TitleLevels(now="Platform Engineer"),
            location="Austin, TX",
        ),
        row(2, skills=["kubernetes", "kafka"]),
    ]
    repo = FakeSearchRepository(rows)
    service = SuggestService(repo, FakeSkillRepository(), Vocabulary())
    found = await service.suggest("kub")
    assert [(s.text, s.kind, s.count) for s in found] == [("Kubernetes", SKILL, 2)]
    assert [s.text for s in await service.suggest("platf")] == ["platform engineer"]
    assert [s.text for s in await service.suggest("aust")] == ["austin, tx"]
    assert repo.vocabulary_calls == 1


async def test_unknown_skill_ids_are_shown_as_stored() -> None:
    class Unnamed(FakeSearchRepository):
        async def vocabulary(self) -> dict[str, list[FacetBucket]]:
            return {"skill": [FacetBucket(value="quarkus", count=3)]}

    service = SuggestService(Unnamed(), FakeSkillRepository(), Vocabulary())
    assert [s.text for s in await service.suggest("quar")] == ["quarkus"]


async def test_terms_are_read_once_at_a_time_and_again_when_stale() -> None:
    loads = 0

    async def load() -> list[Term]:
        nonlocal loads
        loads += 1
        await asyncio.sleep(0)
        return TERMS

    vocabulary = Vocabulary()
    await asyncio.gather(*(vocabulary.terms(load) for _ in range(5)))
    assert loads == 1
    stale = Vocabulary(ttl_s=0)
    await stale.terms(load)
    await stale.terms(load)
    assert loads == 3


async def test_a_failed_read_is_raised_and_retried_next_time() -> None:
    calls = 0

    async def load() -> list[Term]:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise UpstreamError("Search is unavailable right now")
        return TERMS

    vocabulary = Vocabulary()
    with pytest.raises(UpstreamError):
        await vocabulary.terms(load)
    assert await vocabulary.terms(load) == TERMS
