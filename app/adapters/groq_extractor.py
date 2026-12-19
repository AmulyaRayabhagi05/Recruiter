"""LLM extractor via Groq's OpenAI-compatible chat API (free tier, very fast inference).

Called once per resume at ingest, never at search time. The text it receives has
contact details redacted. Any failure (rate limit, timeout, bad JSON) raises
UpstreamError, so the job is retried later instead of storing half-parsed data.
"""

import asyncio
import json
import logging
import time
from typing import Any

import httpx
from pydantic import ValidationError

from app.adapters.heuristic_extractor import years_of_experience
from app.core.errors import UpstreamError
from app.core.limits import MAX_LLM_INPUT_CHARS
from app.models.resume import NewResume, ResumeSections
from app.services.starter_skills import categories_for, normalize_skills

logger = logging.getLogger(__name__)

GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"
TIMEOUT_SECONDS = 30.0

# A filled-in example instead of a full JSON schema: far fewer tokens, and small
# models follow an example more reliably than an abstract schema.
_EXAMPLE = {
    "name": "Jane Doe",
    "headline": "Backend Engineer",
    "location": "Dallas, TX",
    "summary": "One or two sentences.",
    "skills": ["python", "aws", "docker"],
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
    "skills as short lowercase names (e.g. 'aws', 'react', 'postgresql'). "
    "Contact details were removed on purpose; ignore [email]/[phone]/[link] markers."
)


class GroqExtractor:
    def __init__(
        self,
        api_key: str,
        model: str,
        min_interval_seconds: float,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self._api_key = api_key
        self._model = model
        self._min_interval = min_interval_seconds
        self._client = client or httpx.AsyncClient(timeout=TIMEOUT_SECONDS)
        self._pace_lock = asyncio.Lock()
        self._last_call = 0.0

    async def _pace(self) -> None:
        """Space calls out to stay under the free tier's requests-per-minute limit."""
        async with self._pace_lock:
            wait = self._last_call + self._min_interval - time.monotonic()
            if wait > 0:
                await asyncio.sleep(wait)
            self._last_call = time.monotonic()

    async def _complete(self, text: str) -> str:
        await self._pace()
        payload = {
            "model": self._model,
            "temperature": 0,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": text[:MAX_LLM_INPUT_CHARS]},
            ],
        }
        try:
            res = await self._client.post(
                GROQ_URL, json=payload, headers={"Authorization": f"Bearer {self._api_key}"}
            )
        except httpx.HTTPError as exc:
            raise UpstreamError("LLM request failed") from exc
        if res.status_code != httpx.codes.OK:
            logger.warning("llm.http_error", extra={"status": res.status_code})
            raise UpstreamError(f"LLM returned HTTP {res.status_code}")
        try:
            content: str = res.json()["choices"][0]["message"]["content"]
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise UpstreamError("LLM response had an unexpected shape") from exc
        return content

    async def extract(self, text: str, sections: ResumeSections) -> NewResume:
        start = time.perf_counter()
        raw = await self._complete(text)
        try:
            data: dict[str, Any] = json.loads(raw)
            data["skills"] = normalize_skills(data.get("skills") or [])
            data["skill_categories"] = categories_for(data["skills"])
            resume = NewResume.model_validate(data)
            # Computed from the dates (vs asking the model): arithmetic is not an LLM strength.
            resume.years_experience = years_of_experience(resume.jobs)
        except (json.JSONDecodeError, ValidationError, AttributeError, TypeError) as exc:
            raise UpstreamError("LLM returned data in the wrong shape") from exc
        logger.info(
            "llm.extracted",
            extra={"latency_ms": round((time.perf_counter() - start) * 1000), "model": self._model},
        )
        return resume
