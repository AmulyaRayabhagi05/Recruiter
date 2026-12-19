"""Offline proposer (local/mock): proposes nothing, so new terms wait for a person."""

from app.models.skill import Proposal


class NullSkillProposer:
    async def propose(self, terms: list[str], parents: dict[str, str]) -> dict[str, Proposal]:
        return {}
