import pytest

from app.core.errors import ConflictError, InputValidationError, NotFoundError, UpstreamError
from app.core.limits import MAX_PAGE_SIZE
from app.models.posting import NewPosting, PostingUpdate, Requirements
from app.services.jd_reader import RulesJdReader
from app.services.kb_service import KbService
from app.services.posting_service import RULES, PostingService
from tests.fakes.fake_posting_repository import FakePostingRepository
from tests.fakes.fake_resume_repository import FakeResumeRepository, new_resume
from tests.fakes.fake_search_repository import FakeSearchRepository
from tests.fakes.fake_skill_repository import FakeKbCandidateRepository, FakeSkillRepository

MISSING = "f" * 24


class Llm:
    name = "llama-test"

    def __init__(self, answer: Requirements | None) -> None:
        self.answer = answer

    async def read(self, text: str) -> Requirements:
        if self.answer is None:
            raise UpstreamError("rate limited")
        return self.answer


def service(llm: Llm | None = None, resumes: FakeResumeRepository | None = None) -> PostingService:
    resumes = resumes or FakeResumeRepository()
    kb = KbService(FakeSkillRepository(), FakeKbCandidateRepository(), resumes)
    rules = RulesJdReader(kb, FakeSearchRepository())
    return PostingService(FakePostingRepository(), resumes, kb, rules, llm)


async def test_the_rules_read_when_there_is_no_llm_or_it_fails() -> None:
    for s in (service(), service(Llm(None))):
        result = await s.read("Backend Engineer\nPython and Docker")
        assert result.read_by == RULES
        assert result.requirements.skills == ["python", "docker"]


async def test_the_llms_names_become_kb_ids() -> None:
    answer = Requirements(
        skills=["Python", "Zig Lang", "python"], nice_to_have=["K8s"], certifications=["AWS"]
    )
    result = await service(Llm(answer)).read("anything")
    r = result.requirements
    assert result.read_by == "llama-test"
    assert (r.skills, r.nice_to_have, r.certifications) == (
        ["python", "Zig Lang"],
        ["kubernetes"],
        ["aws"],
    )


async def test_create_get_update_list_and_delete() -> None:
    s = service()
    job = await s.create(NewPosting(title="Data Engineer", requirements=Requirements()))
    assert (await s.get(job.id)).title == "Data Engineer"
    changed = await s.update(job.id, PostingUpdate(requirements=Requirements(skills=["sql"])))
    assert changed.title == "Data Engineer" and changed.requirements.skills == ["sql"]
    assert (await s.update(job.id, PostingUpdate())).requirements.skills == ["sql"]
    assert (await s.update(job.id, PostingUpdate(text="We need SQL"))).text == "We need SQL"
    second = await s.create(NewPosting(title="SRE"))
    first_page = await s.list_page(1, None)
    assert [p.id for p in first_page.items] == [second.id] and first_page.next_cursor
    rest = await s.list_page(1, first_page.next_cursor)
    assert [p.id for p in rest.items] == [job.id] and rest.next_cursor is None
    await s.delete(job.id)
    for call in (s.get(job.id), s.delete(job.id), s.update(job.id, PostingUpdate(title="x"))):
        with pytest.raises(NotFoundError):
            await call


@pytest.mark.parametrize("limit", [0, MAX_PAGE_SIZE + 1])
async def test_list_limits(limit: int) -> None:
    with pytest.raises(InputValidationError):
        await service().list_page(limit, None)


async def test_shortlist_with_notes_once_per_person(monkeypatch: pytest.MonkeyPatch) -> None:
    resumes = FakeResumeRepository()
    ada, alan = await resumes.insert_many(
        [new_resume(headline="Data Engineer"), new_resume("Alan Turing")]
    )
    s = service(resumes=resumes)
    job = await s.create(NewPosting(title="Data Engineer"))
    await s.shortlist(job.id, ada, "strong Spark")
    listed = await s.shortlist(job.id, ada, "call Monday")  # same person: the note changes
    entry = listed.shortlist[0]
    assert len(listed.shortlist) == 1
    assert (entry.name, entry.headline, entry.note) == (
        "Ada Lovelace",
        "Data Engineer",
        "call Monday",
    )
    monkeypatch.setattr("app.services.posting_service.MAX_SHORTLIST", 1)
    with pytest.raises(ConflictError, match="already holds 1"):
        await s.shortlist(job.id, alan, "")
    assert (await s.unshortlist(job.id, ada)).shortlist == []


async def test_shortlist_errors() -> None:
    resumes = FakeResumeRepository()
    [ada] = await resumes.insert_many([new_resume()])
    s = service(resumes=resumes)
    job = await s.create(NewPosting(title="SRE"))
    with pytest.raises(NotFoundError, match="resume"):
        await s.shortlist(job.id, MISSING, "")
    with pytest.raises(NotFoundError, match="job"):
        await s.shortlist(MISSING, ada, "")
    with pytest.raises(NotFoundError, match="job"):
        await s.unshortlist(MISSING, ada)
