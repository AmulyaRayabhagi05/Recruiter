"""MongoDB implementation of the knowledge base (`skills`, `kb_candidates`, `kb_synonyms`).

Each skill document stores `terms`: the term keys of its name and aliases, under a
unique multikey index. That one index answers "which skill is 'k8s'?" and guarantees a
term can never point at two skills.
"""

import logging
from datetime import UTC, datetime

from pymongo import DESCENDING, ReplaceOne, UpdateOne
from pymongo.asynchronous.database import AsyncDatabase
from pymongo.errors import DuplicateKeyError

from app.core.errors import ConflictError
from app.models.skill import CandidateStatus, KbCandidate, Proposal, Skill, SkillSource
from app.repositories.mongo import KB_CANDIDATES, KB_SYNONYMS, SKILLS, Document
from app.services.kb_graph import term_key

logger = logging.getLogger(__name__)

CANDIDATE_SORT = [("count", DESCENDING)]


def terms_of(skill: Skill) -> list[str]:
    # Deprecated skills give their terms up, so a replacement can take them.
    if skill.deprecated:
        return []
    return list(dict.fromkeys(k for k in (term_key(skill.name), *skill.aliases) if k))


def to_doc(skill: Skill) -> Document:
    doc = skill.model_dump(exclude={"id"})
    return {"_id": skill.id, **doc, "terms": terms_of(skill)}


def to_skill(doc: Document) -> Skill:
    doc = dict(doc)
    doc["id"] = doc.pop("_id")
    return Skill.model_validate(doc)


def freeing_updates(
    old: dict[str, list[str]], new: dict[str, Document], missing: list[str]
) -> list[UpdateOne]:
    """Clear terms that change hands, and deprecate skills the import no longer has."""
    changed = [i for i, terms in old.items() if terms and terms != new.get(i, {}).get("terms")]
    clear = [UpdateOne({"_id": i}, {"$set": {"terms": []}}) for i in changed]
    return clear + [UpdateOne({"_id": i}, {"$set": {"deprecated": True}}) for i in missing]


def terms_filter(keys: list[str]) -> Document:
    # `$type` makes the query imply the partial index's filter (see indexes.py), the
    # same trick as external_id: without it the planner can't use ix_skill_terms.
    return {"terms": {"$in": keys, "$type": "string"}}


def candidates_filter(status: CandidateStatus, min_count: int) -> Document:
    return {"status": status.value, "count": {"$gte": min_count}}


class MongoSkillRepository:
    def __init__(self, db: AsyncDatabase[Document]) -> None:
        self._col = db[SKILLS]
        self._synonyms = db[KB_SYNONYMS]

    async def find_by_terms(self, keys: list[str]) -> dict[str, Skill]:
        if not keys:
            return {}
        wanted = set(keys)
        found: dict[str, Skill] = {}
        async for doc in self._col.find(terms_filter(list(wanted))):
            skill = to_skill(doc)
            for key in wanted.intersection(doc["terms"]):
                found[key] = skill
        return found

    async def get_many(self, ids: list[str]) -> dict[str, Skill]:
        if not ids:
            return {}
        return {d["_id"]: to_skill(d) async for d in self._col.find({"_id": {"$in": ids}})}

    async def list_learned(self) -> list[Skill]:
        # Not indexed on purpose: run once per import over a few thousand documents.
        learned = [SkillSource.AUTO.value, SkillSource.REVIEWED.value]
        return [to_skill(d) async for d in self._col.find({"source": {"$in": learned}})]

    async def insert(self, skill: Skill) -> None:
        try:
            await self._col.insert_one(to_doc(skill))
        except DuplicateKeyError as exc:
            raise ConflictError(f"Skill {skill.id} or one of its names already exists") from exc

    async def add_alias(self, skill_id: str, alias: str) -> None:
        key = term_key(alias)
        try:
            await self._col.update_one(
                {"_id": skill_id}, {"$addToSet": {"aliases": key, "terms": key}}
            )
        except DuplicateKeyError as exc:
            raise ConflictError(f"{alias!r} already belongs to another skill") from exc

    async def replace_all(self, skills: list[Skill]) -> dict[str, int]:
        new = {s.id: to_doc(s) for s in skills}
        old = {d["_id"]: d.get("terms", []) async for d in self._col.find({}, {"terms": 1})}
        # Two passes so the unique terms index never sees a term on two documents
        # mid-import: first free every term that is moving or going away...
        missing = [i for i in old if i not in new]
        freeing = freeing_updates(old, new, missing)
        if freeing:
            await self._col.bulk_write(freeing, ordered=False)
        # ...then write the new state.
        await self._col.bulk_write(
            [ReplaceOne({"_id": i}, doc, upsert=True) for i, doc in new.items()], ordered=False
        )
        stats = {"written": len(new), "deprecated": len(missing)}
        logger.info("kb.replaced", extra=stats)
        return stats

    async def save_synonyms(self, skills: list[Skill], replace: bool = False) -> int:
        # Atlas Search "equivalent" mappings: searching any of the names finds the others.
        docs = [
            {"_id": s.id, "mappingType": "equivalent", "synonyms": terms_of(s)}
            for s in skills
            if len(terms_of(s)) > 1
        ]
        if replace:
            await self._synonyms.delete_many({})
        if docs:
            await self._synonyms.bulk_write(
                [ReplaceOne({"_id": d["_id"]}, d, upsert=True) for d in docs], ordered=False
            )
        return len(docs)


class MongoKbCandidateRepository:
    def __init__(self, db: AsyncDatabase[Document]) -> None:
        self._col = db[KB_CANDIDATES]

    async def record(self, terms: list[str]) -> None:
        if not terms:
            return
        now = datetime.now(UTC)
        await self._col.bulk_write(
            [
                UpdateOne(
                    {"_id": t},
                    {
                        "$inc": {"count": 1},
                        "$set": {"last_seen": now},
                        "$setOnInsert": {"status": CandidateStatus.NEW.value, "first_seen": now},
                    },
                    upsert=True,
                )
                for t in dict.fromkeys(terms)
            ],
            ordered=False,
        )

    async def get(self, term: str) -> KbCandidate | None:
        doc = await self._col.find_one({"_id": term})
        return _to_candidate(doc) if doc else None

    async def list(
        self, status: CandidateStatus, limit: int, min_count: int = 1
    ) -> list[KbCandidate]:
        cursor = self._col.find(candidates_filter(status, min_count)).sort(CANDIDATE_SORT)
        return [_to_candidate(d) async for d in cursor.limit(limit)]

    async def set_proposal(self, term: str, proposal: Proposal) -> None:
        await self._col.update_one(
            {"_id": term},
            {"$set": {"proposal": proposal.model_dump(), "status": CandidateStatus.PENDING.value}},
        )

    async def decide(self, term: str, status: CandidateStatus, skill_id: str | None = None) -> None:
        await self._col.update_one(
            {"_id": term}, {"$set": {"status": status.value, "skill_id": skill_id}}
        )


def _to_candidate(doc: Document) -> KbCandidate:
    doc = dict(doc)
    doc["term"] = doc.pop("_id")
    return KbCandidate.model_validate(doc)
