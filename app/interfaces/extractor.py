"""Turns resume text into structured fields. An LLM in staging/prod, rules offline."""

from typing import Protocol

from app.models.resume import NewResume, ResumeSections


class Extractor(Protocol):
    async def extract(self, text: str, sections: ResumeSections) -> NewResume:
        """Structured fields from resume text.

        `text` has contact details already redacted. Contact, sections, file and
        external_id are filled in by the caller, not the extractor.
        Raises UpstreamError when the outside service fails (the job is retried).
        """
        ...
