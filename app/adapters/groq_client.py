"""Groq's OpenAI-compatible chat API in JSON mode (free tier, fast inference).

Shared by every LLM adapter so pacing, timeouts and error handling are written once.
Any failure (rate limit, timeout, non-JSON) raises UpstreamError, so the caller's job
is retried later instead of storing half-parsed data.
"""

import asyncio
import json
import logging
import time
from typing import Any

import httpx

from app.core.errors import UpstreamError
from app.core.limits import MAX_LLM_INPUT_CHARS

logger = logging.getLogger(__name__)

GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"
TIMEOUT_SECONDS = 30.0


class GroqChat:
    def __init__(
        self,
        api_key: str,
        model: str,
        min_interval_seconds: float,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self.model = model
        self._api_key = api_key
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

    async def complete_json(self, system: str, user: str) -> dict[str, Any]:
        """One chat completion, temperature 0, parsed as a JSON object."""
        await self._pace()
        start = time.perf_counter()
        payload = {
            "model": self.model,
            "temperature": 0,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user[:MAX_LLM_INPUT_CHARS]},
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
            data = json.loads(res.json()["choices"][0]["message"]["content"])
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise UpstreamError("LLM response had an unexpected shape") from exc
        if not isinstance(data, dict):
            raise UpstreamError("LLM returned data in the wrong shape")
        latency = round((time.perf_counter() - start) * 1000)
        logger.info("llm.completed", extra={"latency_ms": latency, "model": self.model})
        return data
