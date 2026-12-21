"""LLM job-description reader, via Groq. Called when a recruiter pastes a description,
never per search. Skill names come back as written; the posting service maps them to KB
ids, and any failure falls back to the rules (app/services/jd_reader.py)."""

import json

from pydantic import ValidationError

from app.adapters.groq_client import GroqChat
from app.core.errors import UpstreamError
from app.models.posting import Requirements

# A filled-in example (vs a JSON schema), as in groq_extractor: fewer tokens, followed better.
_EXAMPLE = {
    "title": "Senior Backend Engineer",
    "min_years": 5,
    "max_years": None,
    "skills": ["Python", "PostgreSQL", "AWS"],
    "nice_to_have": ["Kafka", "Terraform"],
    "locations": ["Austin, TX"],
    "certifications": [],
}
SYSTEM_PROMPT = (
    "You read a job description for a recruiter. Reply with one JSON object shaped exactly "
    f"like this example: {json.dumps(_EXAMPLE)}. Rules: skills are the required tools, "
    "technologies and skills, one per item, as written; nice_to_have are the ones the text "
    "calls preferred, a plus, bonus or nice to have; locations only where the person must "
    "be (not 'remote'); certifications only when required; years as numbers or null; never "
    "invent anything that is not in the text."
)


class GroqJdReader:
    def __init__(self, chat: GroqChat) -> None:
        self._chat = chat
        self.name = chat.model

    async def read(self, text: str) -> Requirements:
        data = await self._chat.complete_json(SYSTEM_PROMPT, text)
        try:
            # Unknown keys and nulls dropped: a model adding "summary" is not a failure.
            known = {
                k: v for k, v in data.items() if k in Requirements.model_fields and v is not None
            }
            return Requirements.model_validate(known)
        except ValidationError as exc:
            raise UpstreamError("LLM returned data in the wrong shape") from exc
