import pytest

from app.core.errors import ConflictError, InputValidationError, NotFoundError
from app.models.skill import (
    AcceptCandidate,
    CandidateStatus,
    Proposal,
    Skill,
    SkillSource,
)
from app.services.kb_core import core_skills
from app.services.kb_service import (
    KbService,
    evidence,
    parent_choices,
    set_evidence,
    split_known,
    usable_term,
)
from tests.fakes.fake_resume_repository import FakeResumeRepository, new_resume
from tests.fakes.fake_skill_repository import (
    FakeKbCandidateRepository,
    FakeSkillRepository,
    ScriptedProposer,
)


@pytest.fixture
def skills() -> FakeSkillRepository:
    return FakeSkillRepository()


@pytest.fixture
def candidates() -> FakeKbCandidateRepository:
    return FakeKbCandidateRepository()


@pytest.fixture
def resumes() -> FakeResumeRepository:
    return FakeResumeRepository()


@pytest.fixture
def kb(
    skills: FakeSkillRepository,
    candidates: FakeKbCandidateRepository,
    resumes: FakeResumeRepository,
) -> KbService:
    return KbService(skills, candidates, resumes)


async def test_tag_maps_terms_and_keeps_inherited_separate(kb: KbService) -> None:
    resume = new_resume(skills=["K8s", "Amazon Web Services", "aws", "SuperTool", "  "])
    tagged = await kb.tag(resume)
    assert tagged.skills == ["kubernetes", "aws"]
    assert tagged.skill_ancestors == ["devops", "cloud"]  # not repeated as direct skills
    assert tagged.skill_categories == ["cloud", "devops"]
    assert tagged.unmapped_skills == ["supertool"]


async def test_unknown_terms_become_counted_candidates(
    kb: KbService, candidates: FakeKbCandidateRepository
) -> None:
    await kb.tag(new_resume(skills=["SuperTool"]))
    await kb.tag(new_resume(skills=["supertool", "x" * 80, "one two three four five six"]))
    assert list(candidates.items) == ["supertool"]  # junk terms are not candidates
    assert candidates.items["supertool"].count == 2


async def test_projects_and_certifications_add_evidence(kb: KbService) -> None:
    resume = new_resume(
        projects=[{"name": "P", "skills": ["Postgres", "Unknownlib"]}],
        certifications=[
            {"name": "Microsoft Certified: Azure Fundamentals"},
            {"name": "CPR"},
            {"name": "AWS Certified Data Engineer"},  # "data" is a category, not taken
        ],
    )
    tagged = await kb.tag(resume)
    assert tagged.projects[0].skills == ["postgresql"]
    assert tagged.certifications[0].skills == ["azure"]
    assert tagged.certifications[1].skills == []
    assert tagged.certifications[2].skills == ["aws"]
    assert tagged.skills == ["postgresql", "azure", "aws"]
    assert tagged.unmapped_skills == ["unknownlib"]  # from the project list


async def test_deprecated_skill_resolves_to_its_replacement(kb: KbService) -> None:
    old = Skill(
        id="old-react",
        name="ReactJS Classic",
        source=SkillSource.CURATED,
        deprecated=True,
        replaced_by="react",
    )
    gone = old.model_copy(update={"id": "gone", "replaced_by": None})
    found = await kb._current({"reactjs classic": old, "gone": gone, "aws": core_skills()["aws"]})
    assert [s.id for s in found.values()] == ["react", "gone", "aws"]


async def test_resolve_and_get(kb: KbService) -> None:
    assert (await kb.resolve("k8s")).id == "kubernetes"
    assert (await kb.get_skill("aws")).name == "AWS"
    with pytest.raises(NotFoundError):
        await kb.resolve("not a skill")
    with pytest.raises(NotFoundError):
        await kb.get_skill("nope")


async def _seen(kb: KbService, term: str, times: int = 1) -> None:
    for _ in range(times):
        await kb.tag(new_resume(skills=[term]))


async def test_accept_creates_skill_and_retags_resumes(
    kb: KbService, resumes: FakeResumeRepository, skills: FakeSkillRepository
) -> None:
    [rid] = await resumes.insert_many([await kb.tag(new_resume(skills=["Supabase", "aws"]))])
    skill = await kb.accept(
        "supabase", AcceptCandidate(name="Supabase", parents=["database"], aliases=["supa base"])
    )
    assert skill.id == "supabase" and skill.source is SkillSource.REVIEWED
    assert skill.ancestors == ["database"] and skill.categories == ["database"]
    assert skill.aliases == ["supa base"]
    after = resumes.items[rid]
    assert after.skills == ["aws", "supabase"] and after.unmapped_skills == []
    assert "database" in after.skill_categories
    assert "supabase" in skills.synonyms


async def test_accept_uses_the_proposal_when_reviewer_gives_nothing(
    kb: KbService, candidates: FakeKbCandidateRepository
) -> None:
    await _seen(kb, "sveltekit")
    await candidates.set_proposal(
        "sveltekit", Proposal(is_skill=True, name="SvelteKit", parents=["frontend"], confidence=0.5)
    )
    skill = await kb.accept("sveltekit", AcceptCandidate())
    assert (skill.name, skill.parents) == ("SvelteKit", ["frontend"])
    assert candidates.items["sveltekit"].status is CandidateStatus.ACCEPTED


async def test_accept_known_name_becomes_an_alias(
    kb: KbService, skills: FakeSkillRepository
) -> None:
    await _seen(kb, "kube")
    skill = await kb.accept("kube", AcceptCandidate(name="Kubernetes"))
    assert skill.id == "kubernetes"
    assert "kube" in skills.skills["kubernetes"].aliases


@pytest.mark.parametrize(
    ("decision", "error"),
    [
        (AcceptCandidate(), InputValidationError),  # no parents anywhere
        (AcceptCandidate(parents=["ghost"]), InputValidationError),
    ],
)
async def test_accept_validates_parents(
    kb: KbService, decision: AcceptCandidate, error: type[Exception]
) -> None:
    await _seen(kb, "newtool")
    with pytest.raises(error):
        await kb.accept("newtool", decision)


async def test_accept_or_reject_twice_is_conflict_and_missing_is_404(kb: KbService) -> None:
    await _seen(kb, "newtool")
    assert (await kb.reject("newtool")).status is CandidateStatus.REJECTED
    with pytest.raises(ConflictError):
        await kb.accept("newtool", AcceptCandidate(parents=["data"]))
    with pytest.raises(NotFoundError):
        await kb.reject("never-seen")


async def test_new_id_avoids_existing_ids(kb: KbService, skills: FakeSkillRepository) -> None:
    retired = Skill(id="redis-cache", name="Old", source=SkillSource.REVIEWED, deprecated=True)
    skills.skills["redis-cache"] = retired
    await _seen(kb, "redis cache")
    skill = await kb.accept("redis cache", AcceptCandidate(parents=["database"]))
    assert skill.id == "redis-cache-2"


async def test_propose_applies_confidence_rules(
    kb: KbService, candidates: FakeKbCandidateRepository, skills: FakeSkillRepository
) -> None:
    for term in ["supabase", "teamwork", "vagueterm", "maybe", "once"]:
        await _seen(kb, term, times=1 if term == "once" else 2)
    proposer = ScriptedProposer(
        {
            "supabase": Proposal(
                is_skill=True, name="Supabase", parents=["database"], confidence=0.9
            ),
            "teamwork": Proposal(is_skill=False, confidence=0.95),
            "vagueterm": Proposal(
                is_skill=True, name="Vague", parents=["database"], confidence=0.6
            ),
            "maybe": Proposal(
                is_skill=True, name="Maybe", parents=["not-allowed"], confidence=0.99
            ),
        }
    )
    outcome = await kb.propose(proposer, limit=10)
    assert outcome == {"auto_accepted": 1, "rejected": 1, "pending": 2}
    assert skills.skills["supabase"].source is SkillSource.AUTO
    assert candidates.items["teamwork"].status is CandidateStatus.REJECTED
    assert candidates.items["vagueterm"].status is CandidateStatus.PENDING
    assert candidates.items["once"].status is CandidateStatus.NEW  # seen once: not asked
    assert "once" not in proposer.calls[0]


async def test_retag_all_and_none(kb: KbService, resumes: FakeResumeRepository) -> None:
    assert await kb.retag() == 0
    [rid] = await resumes.insert_many([new_resume(skills=["aws-s3", "gone"], skill_categories=[])])
    assert await kb.retag() == 1
    after = resumes.items[rid]
    assert after.skills == ["aws-s3", "gone"]  # unknown ids are kept, not dropped
    assert after.skill_ancestors == ["aws", "cloud"] and after.skill_categories == ["cloud"]


def test_usable_term_and_parent_choices() -> None:
    assert usable_term(" Apache  Spark ") == "apache spark"
    assert usable_term("") is None
    choices = parent_choices()
    assert choices["cloud"] == "Cloud" and len(choices) == len(core_skills())


async def test_null_proposer_proposes_nothing() -> None:
    from app.adapters.null_skill_proposer import NullSkillProposer

    assert await NullSkillProposer().propose(["x"], {"cloud": "Cloud"}) == {}


async def test_read_query_finds_skills_in_order_and_keeps_other_words(kb: KbService) -> None:
    skills, words = await kb.read_query("Senior Amazon Web Services and k8s engineer")
    assert [s.id for s in skills] == ["aws", "kubernetes"]  # longest phrase, query order
    assert words == ["senior", "and", "engineer"]
    assert await kb.read_query("") == ([], [])


async def test_lookup_keys_by_term(kb: KbService) -> None:
    found = await kb.lookup(["AWS", "K8s", "unknown thing"])
    assert {k: s.id for k, s in found.items()} == {"aws": "aws", "k8s": "kubernetes"}


async def test_tag_records_which_skills_the_work_shows(kb: KbService) -> None:
    resume = new_resume(
        skills=["Python", "AWS", "Go", "Kubernetes"],
        jobs=[{"company": "A", "title": "Python Developer"}],
        sections={"experience": "Ran k8s clusters on Amazon Web Services."},
        projects=[{"name": "Tool", "skills": ["Docker"]}],
    )
    tagged = await kb.tag(resume)
    # Go is only listed: no evidence. Docker came from a project, so it counts.
    assert tagged.evidenced_skills == ["python", "aws", "kubernetes", "docker"]
    assert "go" in tagged.skills and "go" not in tagged.evidenced_skills
    assert "cloud" in tagged.evidenced_ancestors
    assert tagged.category_strength["cloud"] == 2  # aws and kubernetes


def test_evidence_ignores_single_letters_and_needs_whole_words() -> None:
    skills = {s.id: s for s in core_skills().values()}
    shown, _, strength = evidence([skills["java"], skills["go"]], "Used javascript. Plan C.")
    assert shown == [] and strength == {}


async def test_retag_recomputes_evidence(kb: KbService, resumes: FakeResumeRepository) -> None:
    resume = new_resume(skills=["aws"], sections={"experience": "Built on AWS."})
    [rid] = await resumes.insert_many([resume])
    assert await kb.retag() == 1
    assert resumes.items[rid].evidenced_skills == ["aws"]
    assert resumes.items[rid].category_strength == {"cloud": 1}


async def test_categories_in_reads_job_titles(kb: KbService) -> None:
    found = await kb.categories_in(["Cloud Engineer", "Kubernetes Admin", "Chef", "Cloud Engineer"])
    assert found == {
        "Cloud Engineer": {"cloud"},
        "Kubernetes Admin": {"devops", "cloud"},
        "Chef": set(),
    }


def test_split_known_and_set_evidence() -> None:
    aws = core_skills()["aws"]
    unmapped, direct = split_known(["aws", "quarkus", "quarkus"], ["aws"], {"aws": aws})
    assert unmapped == ["quarkus"] and [s.id for s in direct] == ["aws", "aws"]

    resume = new_resume()
    set_evidence(resume, direct, shown=[aws])  # a project skill counts without text
    assert resume.evidenced_skills == ["aws"] and "cloud" in resume.evidenced_ancestors


async def test_tag_and_retag_keep_titles_by_recency(
    kb: KbService, resumes: FakeResumeRepository
) -> None:
    jobs = [
        {"company": "A", "title": "Java Developer", "start": "2015-01-01", "end": "2018-01-01"},
        {"company": "B", "title": "Cloud Engineer", "start": "2021-01-01"},  # current
        {"company": "C", "title": "Kubernetes Admin", "start": "2018-02-01", "end": "2020-12-01"},
    ]
    tagged = await kb.tag(new_resume(jobs=jobs))
    assert (tagged.titles.now, tagged.titles.before) == ("Cloud Engineer", "Kubernetes Admin")
    assert tagged.titles.older == ["Java Developer"]
    assert tagged.titles.now_categories == ["cloud"]

    [rid] = await resumes.insert_many([new_resume(jobs=jobs)])  # stored before titles existed
    assert await kb.retag() == 1
    assert resumes.items[rid].titles == tagged.titles
