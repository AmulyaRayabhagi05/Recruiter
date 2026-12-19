"""In-memory knowledge base for unit tests, seeded from the real curated core."""

from datetime import UTC, datetime

from app.core.errors import ConflictError
from app.models.skill import CandidateStatus, KbCandidate, Proposal, Skill, SkillSource
from app.services.kb_core import core_skills
from app.services.kb_graph import term_key

_TS = datetime(2026, 1, 1, tzinfo=UTC)


def _terms(skill: Skill) -> list[str]:
    return [] if skill.deprecated else [term_key(skill.name), *skill.aliases]


class FakeSkillRepository:
    def __init__(self, skills: list[Skill] | None = None) -> None:
        self.skills: dict[str, Skill] = {}
        self.synonyms: dict[str, list[str]] = {}
        for skill in core_skills().values() if skills is None else skills:
            self.skills[skill.id] = skill

    async def find_by_terms(self, keys: list[str]) -> dict[str, Skill]:
        return {k: s for s in self.skills.values() for k in _terms(s) if k in keys}

    async def get_many(self, ids: list[str]) -> dict[str, Skill]:
        return {i: self.skills[i] for i in ids if i in self.skills}

    async def list_learned(self) -> list[Skill]:
        learned = (SkillSource.AUTO, SkillSource.REVIEWED)
        return [s for s in self.skills.values() if s.source in learned]

    async def insert(self, skill: Skill) -> None:
        taken = await self.find_by_terms(_terms(skill))
        if skill.id in self.skills or taken:
            raise ConflictError(f"{skill.id} clashes")
        self.skills[skill.id] = skill

    async def add_alias(self, skill_id: str, alias: str) -> None:
        skill = self.skills[skill_id]
        self.skills[skill_id] = skill.model_copy(update={"aliases": [*skill.aliases, alias]})

    async def replace_all(self, skills: list[Skill]) -> dict[str, int]:
        missing = [i for i in self.skills if i not in {s.id for s in skills}]
        for i in missing:
            self.skills[i] = self.skills[i].model_copy(update={"deprecated": True})
        self.skills.update({s.id: s for s in skills})
        return {"written": len(skills), "deprecated": len(missing)}

    async def save_synonyms(self, skills: list[Skill], replace: bool = False) -> int:
        if replace:
            self.synonyms.clear()
        entries = {s.id: _terms(s) for s in skills if len(_terms(s)) > 1}
        self.synonyms.update(entries)
        return len(entries)


class FakeKbCandidateRepository:
    def __init__(self) -> None:
        self.items: dict[str, KbCandidate] = {}

    async def record(self, terms: list[str]) -> None:
        for term in dict.fromkeys(terms):
            old = self.items.get(term)
            self.items[term] = (
                old.model_copy(update={"count": old.count + 1})
                if old
                else KbCandidate(
                    term=term, count=1, status=CandidateStatus.NEW, first_seen=_TS, last_seen=_TS
                )
            )

    async def get(self, term: str) -> KbCandidate | None:
        return self.items.get(term)

    async def list(
        self, status: CandidateStatus, limit: int, min_count: int = 1
    ) -> list[KbCandidate]:
        hits = [c for c in self.items.values() if c.status == status and c.count >= min_count]
        return sorted(hits, key=lambda c: -c.count)[:limit]

    async def set_proposal(self, term: str, proposal: Proposal) -> None:
        self.items[term] = self.items[term].model_copy(
            update={"proposal": proposal, "status": CandidateStatus.PENDING}
        )

    async def decide(self, term: str, status: CandidateStatus, skill_id: str | None = None) -> None:
        self.items[term] = self.items[term].model_copy(
            update={"status": status, "skill_id": skill_id}
        )


class ScriptedProposer:
    """Returns prepared proposals and records what it was asked."""

    def __init__(self, proposals: dict[str, Proposal]) -> None:
        self.proposals = proposals
        self.calls: list[list[str]] = []

    async def propose(self, terms: list[str], parents: dict[str, str]) -> dict[str, Proposal]:
        self.calls.append(terms)
        return {t: p for t, p in self.proposals.items() if t in terms}
