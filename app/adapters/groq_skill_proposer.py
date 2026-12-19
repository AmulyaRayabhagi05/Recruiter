"""LLM proposer: where do unknown terms belong in the knowledge base? Via Groq.

Batched (many terms per call) because it runs over a queue of terms on the free tier.
The model may only pick parents from the ids it is given, and must say how sure it is;
the service auto-accepts only confident answers.
"""

import logging

from pydantic import ValidationError

from app.adapters.groq_client import GroqChat
from app.models.skill import Proposal

logger = logging.getLogger(__name__)

SYSTEM_PROMPT = (
    "You maintain a taxonomy of professional skills for searching resumes. For each term, "
    "decide if it is a real skill, tool, technology or certification a recruiter would "
    "search for (not a typo, sentence, soft phrase or company name). If it is, give its "
    "proper name, 1-3 parents chosen ONLY from the allowed ids, other common names it goes "
    "by, and your confidence from 0 to 1. Reply with JSON: "
    '{"proposals": [{"term": "...", "is_skill": true, "name": "...", "parents": ["id"], '
    '"aliases": ["..."], "confidence": 0.9}]}'
)


class GroqSkillProposer:
    def __init__(self, chat: GroqChat) -> None:
        self._chat = chat

    async def propose(self, terms: list[str], parents: dict[str, str]) -> dict[str, Proposal]:
        allowed = "\n".join(f"{i}: {name}" for i, name in parents.items())
        user = f"Allowed parent ids:\n{allowed}\n\nTerms:\n" + "\n".join(terms)
        data = await self._chat.complete_json(SYSTEM_PROMPT, user)
        wanted = set(terms)
        out: dict[str, Proposal] = {}
        for item in data.get("proposals") or []:
            try:
                term = str(item.pop("term"))
                proposal = Proposal.model_validate(item)
            except (KeyError, AttributeError, ValidationError):
                logger.warning("kb.bad_proposal")  # skip one bad item, keep the rest
                continue
            if term in wanted:
                proposal.parents = [p for p in proposal.parents if p in parents]
                out[term] = proposal
        return out
