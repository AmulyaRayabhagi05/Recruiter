"""LLM extractor: resume text -> structured fields, via Groq.

Called once per resume at ingest, never at search time. The text it receives has
contact details redacted. Skill names are returned as written; the knowledge base
maps them to ids afterwards (app/services/kb_service.py).
"""

import json

from pydantic import ValidationError

from app.adapters.groq_client import GroqChat
from app.adapters.heuristic_extractor import years_of_experience
from app.core.errors import UpstreamError
from app.models.resume import NewResume, ResumeSections

# A filled-in example instead of a full JSON schema: far fewer tokens, and small
# models follow an example more reliably than an abstract schema.
_EXAMPLE = {
    "name": "Jane Doe",
    "headline": "Backend Engineer",
    "location": "Dallas, TX",
    "summary": "One or two sentences.",
    "skills": ["Python", "AWS", "Docker"],
    "jobs": [{"company": "Acme", "title": "Backend Engineer", "start": "2021-03-01", "end": None}],
    "education": [
        {"school": "UT Dallas", "degree": "BS", "field": "Computer Science", "year": 2018}
    ],
    "certifications": [
        {"name": "AWS Certified Solutions Architect", "issuer": "AWS", "year": 2023}
    ],
    "projects": [{"name": "Search tool", "description": "What it does.", "skills": ["python"]}],
    "languages": [{"language": "English", "level": "native"}],
}
SYSTEM_PROMPT = (
    "You extract structured data from a resume. Reply with one JSON object shaped exactly "
    f"like this example: {json.dumps(_EXAMPLE)}. Rules: use null or [] when unknown; never "
    "invent facts; dates as YYYY-MM-DD (day 01 if unknown), end null for a current job; "
    "skills exactly as written in the resume, one per item (e.g. 'AWS', 'React.js', "
    "'Delta Lake'): don't shorten or merge them, they are matched to a taxonomy later. "
    "Contact details were removed on purpose; ignore [email]/[phone]/[link] markers."
)


class GroqExtractor:
    def __init__(self, chat: GroqChat) -> None:
        self._chat = chat

    async def extract(self, text: str, sections: ResumeSections) -> NewResume:
        data = await self._chat.complete_json(SYSTEM_PROMPT, text)
        try:
            if not isinstance(data.get("skills") or [], list):
                raise TypeError("skills must be a list")
            data["skills"] = [s.strip() for s in data.get("skills") or [] if s and s.strip()]
            resume = NewResume.model_validate(data)
        except (ValidationError, AttributeError, TypeError) as exc:
            raise UpstreamError("LLM returned data in the wrong shape") from exc
        # Computed from the dates (vs asking the model): arithmetic is not an LLM strength.
        resume.years_experience = years_of_experience(resume.jobs)
        return resume
