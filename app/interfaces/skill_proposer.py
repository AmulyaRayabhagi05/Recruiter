"""Suggests where unknown terms belong in the knowledge base (an LLM in staging/prod)."""

from typing import Protocol

from app.models.skill import Proposal


class SkillProposer(Protocol):
    async def propose(self, terms: list[str], parents: dict[str, str]) -> dict[str, Proposal]:
        """term -> proposal, for the terms it has an opinion on. `parents` maps the
        allowed parent ids to names; proposals may only use those ids.
        Raises UpstreamError when the outside service fails."""
        ...
