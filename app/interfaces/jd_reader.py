"""Reads a job description into requirements (an LLM when configured; rules otherwise)."""

from typing import Protocol

from app.models.posting import Requirements


class JdReader(Protocol):
    name: str  # shown as `read_by`, e.g. the LLM model

    async def read(self, text: str) -> Requirements:
        """Requirements from a job description. Skills may be names as written; the
        caller maps them to KB ids. Raises UpstreamError when the outside service fails."""
        ...
