import argparse

import pytest
from pymongo.asynchronous.database import AsyncDatabase

from app.core.errors import ConflictError
from app.models.skill import CandidateStatus, Proposal, Skill, SkillSource
from app.repositories.indexes import ensure_indexes
from app.repositories.mongo import KB_CANDIDATES, KB_SYNONYMS, RESUMES, SKILLS, Document
from app.repositories.resume_repository import MongoResumeRepository, tags_filter
from app.repositories.skill_repository import (
    CANDIDATE_SORT,
    MongoKbCandidateRepository,
    MongoSkillRepository,
    candidates_filter,
    terms_filter,
)
from app.services.kb_core import core_skills
from scripts.import_kb import run as import_kb
from tests.fakes.fake_resume_repository import new_resume
from tests.integration.conftest import TEST_URI
from tests.integration.explain import assert_uses_index


@pytest.fixture
async def skills(db: AsyncDatabase[Document]) -> MongoSkillRepository:
    await ensure_indexes(db)
    repo = MongoSkillRepository(db)
    await repo.replace_all(list(core_skills().values()))
    return repo


async def test_find_by_terms_and_get_many(skills: MongoSkillRepository) -> None:
    found = await skills.find_by_terms(["k8s", "kubernetes", "aws", "nope"])
    assert {k: s.id for k, s in found.items()} == {
        "k8s": "kubernetes",
        "kubernetes": "kubernetes",
        "aws": "aws",
    }
    assert set(await skills.get_many(["aws", "ghost"])) == {"aws"}
    assert await skills.find_by_terms([]) == {} and await skills.get_many([]) == {}


async def test_a_term_can_belong_to_one_skill_only(skills: MongoSkillRepository) -> None:
    clash = Skill(id="kube2", name="Kube Two", aliases=["k8s"], source=SkillSource.REVIEWED)
    with pytest.raises(ConflictError):
        await skills.insert(clash)
    await skills.insert(clash.model_copy(update={"aliases": ["kube two alt"]}))
    with pytest.raises(ConflictError):
        await skills.add_alias("kube2", "k8s")
    await skills.add_alias("kube2", "KubeTwo")
    assert (await skills.find_by_terms(["kubetwo"]))["kubetwo"].id == "kube2"


async def test_replace_all_moves_terms_and_deprecates_missing(
    skills: MongoSkillRepository,
) -> None:
    current = list(core_skills().values())
    # "k8s" moves from kubernetes to a new skill, and terraform disappears.
    kube = core_skills()["kubernetes"].model_copy(update={"aliases": []})
    k8s = Skill(id="k8s-only", name="K8s", source=SkillSource.CURATED)
    rest = [s for s in current if s.id not in ("kubernetes", "terraform")]
    assert await skills.replace_all([*rest, kube, k8s]) == {
        "written": len(rest) + 2,
        "deprecated": 1,
    }
    assert (await skills.find_by_terms(["k8s"]))["k8s"].id == "k8s-only"
    terraform = (await skills.get_many(["terraform"]))["terraform"]
    assert terraform.deprecated  # kept, so old resume tags still resolve
    assert await skills.find_by_terms(["terraform"]) == {}


async def test_learned_skills_and_synonyms(
    skills: MongoSkillRepository, db: AsyncDatabase[Document]
) -> None:
    learned = Skill(id="supabase", name="Supabase", aliases=["supa"], source=SkillSource.AUTO)
    await skills.insert(learned)
    assert [s.id for s in await skills.list_learned()] == ["supabase"]
    written = await skills.save_synonyms(list(core_skills().values()), replace=True)
    assert written == await db[KB_SYNONYMS].count_documents({})
    k8s = await db[KB_SYNONYMS].find_one({"_id": "kubernetes"})
    assert k8s is not None and k8s["mappingType"] == "equivalent" and "k8s" in k8s["synonyms"]
    assert await db[KB_SYNONYMS].find_one({"_id": "docker"}) is None  # no aliases, no entry


async def test_candidates_count_list_and_decide(db: AsyncDatabase[Document]) -> None:
    await ensure_indexes(db)
    repo = MongoKbCandidateRepository(db)
    await repo.record(["supabase", "teamwork", "supabase"])  # repeats in one resume count once
    await repo.record(["supabase"])
    await repo.record([])
    new = await repo.list(CandidateStatus.NEW, 10)
    assert [(c.term, c.count) for c in new] == [("supabase", 2), ("teamwork", 1)]
    assert [c.term for c in await repo.list(CandidateStatus.NEW, 10, min_count=2)] == ["supabase"]
    await repo.set_proposal("supabase", Proposal(is_skill=True, name="Supabase", confidence=0.5))
    got = await repo.get("supabase")
    assert got is not None and got.status is CandidateStatus.PENDING and got.proposal is not None
    await repo.decide("supabase", CandidateStatus.ACCEPTED, "supabase")
    done = await repo.get("supabase")
    assert done is not None and done.skill_id == "supabase"
    assert await repo.get("ghost") is None


async def test_resume_tags_read_and_write(db: AsyncDatabase[Document]) -> None:
    await ensure_indexes(db)
    resumes = MongoResumeRepository(db)
    ids = await resumes.insert_many(
        [new_resume(skills=["aws"]), new_resume(unmapped_skills=["supabase"]), new_resume()]
    )
    assert [t.id for t in await resumes.list_tags(["aws"])] == [ids[0]]
    assert [t.id for t in await resumes.list_tags(unmapped=["supabase"])] == [ids[1]]
    assert len(await resumes.list_tags()) == 3
    assert await resumes.list_tags([], []) == []
    [row] = await resumes.list_tags(["aws"])
    await resumes.set_tags([row.model_copy(update={"skill_categories": ["cloud"]})])
    await resumes.set_tags([])
    got = await resumes.get_by_id(ids[0])
    assert got is not None and got.skill_categories == ["cloud"]


async def test_kb_queries_use_indexes(
    skills: MongoSkillRepository, db: AsyncDatabase[Document]
) -> None:
    await assert_uses_index(db[SKILLS], terms_filter(["k8s", "aws"]))
    await db[KB_CANDIDATES].insert_many(
        [{"_id": f"t{i}", "status": "new", "count": i} for i in range(50)]
    )
    await assert_uses_index(
        db[KB_CANDIDATES], candidates_filter(CandidateStatus.NEW, 2), CANDIDATE_SORT, limit=10
    )
    await db[RESUMES].insert_many([{"skills": [f"s{i}"], "unmapped_skills": []} for i in range(50)])
    await assert_uses_index(db[RESUMES], tags_filter(["s1"], ["t1"]))


async def test_import_script_core_only_with_retag(db: AsyncDatabase[Document]) -> None:
    await MongoResumeRepository(db).insert_many([new_resume(skills=["aws-s3"])])
    args = argparse.Namespace(
        uri=TEST_URI, db=db.name, allow_cloud=False, core_only=True, onet_dir=None,
        onet_version="31_1", retag=True,
    )  # fmt: skip
    build = await import_kb(args)
    assert len(build.skills) == len(core_skills())
    doc = await db[RESUMES].find_one({})
    assert doc is not None and doc["skill_ancestors"] == ["aws", "cloud"]
