"""Knowledge-base storage: skills, review candidates and search synonyms."""

from typing import Protocol

from app.models.skill import CandidateStatus, KbCandidate, Proposal, Skill


class SkillRepository(Protocol):
    async def find_by_terms(self, keys: list[str]) -> dict[str, Skill]:
        """term key -> the (non-deprecated) skill that owns it, for the keys that match."""
        ...

    async def get_many(self, ids: list[str]) -> dict[str, Skill]:
        """id -> skill (deprecated ones included, so old tags still resolve)."""
        ...

    async def list_learned(self) -> list[Skill]:
        """Skills added from resumes (auto or reviewed), which an import must keep."""
        ...

    async def insert(self, skill: Skill) -> None:
        """Raises ConflictError if the id or one of its terms is already taken."""
        ...

    async def add_alias(self, skill_id: str, alias: str) -> None: ...

    async def replace_all(self, skills: list[Skill]) -> dict[str, int]:
        """Make the stored KB equal `skills` (an import). Ids missing from `skills` are
        deprecated, never deleted. Returns counts: written, deprecated."""
        ...

    async def save_synonyms(self, skills: list[Skill], replace: bool = False) -> int:
        """Write Atlas Search synonym entries (name + aliases) for these skills.
        replace=True rebuilds the whole collection. Returns entries written."""
        ...


class KbCandidateRepository(Protocol):
    async def record(self, terms: list[str]) -> None:
        """Count one more sighting of each unknown term (creating it as new)."""
        ...

    async def get(self, term: str) -> KbCandidate | None: ...

    async def list(
        self, status: CandidateStatus, limit: int, min_count: int = 1
    ) -> list[KbCandidate]:
        """Most-seen first."""
        ...

    async def set_proposal(self, term: str, proposal: Proposal) -> None:
        """Store the LLM's proposal and mark the term pending review."""
        ...

    async def decide(
        self, term: str, status: CandidateStatus, skill_id: str | None = None
    ) -> None: ...
