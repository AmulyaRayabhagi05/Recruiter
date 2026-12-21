"""Search-box suggestions: completes what the recruiter is typing with skills, current job
titles and locations that resumes in the portal actually hold, commonest first.

Terms are read once and kept in memory (vs asking the search engine on every keystroke):
a keystroke then costs a scan of ~3,000 short strings, well under a millisecond, instead
of a facet query over every resume (tens of ms locally, more on a free host). The cost is
that new terms show up after SUGGEST_TTL_S.
"""

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from app.core.limits import MAX_SUGGESTIONS, MIN_SUGGEST_CHARS, SUGGEST_TTL_S
from app.interfaces.search_repository import SearchRepository
from app.interfaces.skill_repository import SkillRepository
from app.models.search import Suggestion, SuggestionKind

logger = logging.getLogger(__name__)

# The last few words typed are completed together, so "data eng" finds "data engineer".
MAX_FRAGMENT_WORDS = 3


@dataclass(frozen=True)
class Term:
    text: str
    kind: SuggestionKind
    count: int

    @property
    def key(self) -> str:
        return self.text.lower()


class Vocabulary:
    """The terms, shared by every request of one app (kept on app.state)."""

    def __init__(self, ttl_s: float = SUGGEST_TTL_S) -> None:
        self._ttl_s = ttl_s
        self._terms: list[Term] = []
        self._loaded_at: float | None = None
        self._lock = asyncio.Lock()

    async def terms(self, load: Callable[[], Awaitable[list[Term]]]) -> list[Term]:
        if self._fresh():
            return self._terms
        # One load at a time: a burst of keystrokes after a cold start reads the terms once.
        async with self._lock:
            if not self._fresh():
                self._terms = await load()
                self._loaded_at = time.monotonic()
        return self._terms

    def _fresh(self) -> bool:
        return self._loaded_at is not None and time.monotonic() - self._loaded_at < self._ttl_s


def matches(key: str, fragment: str) -> bool:
    """The term starts with the fragment, or one of its words does ("kaf" -> "apache kafka")."""
    return f" {key}".find(f" {fragment}") >= 0


def complete(query: str, terms: list[Term], limit: int = MAX_SUGGESTIONS) -> list[Suggestion]:
    """Whole-query suggestions: the longest run of last words that some term completes,
    replaced by each such term. Terms that start with it come before those with a word that
    does; then the commonest. Nothing once the query ends in a space (the word is done)."""
    words = query.lower().split()
    if not words or query[-1:].isspace():
        return []
    for n in range(min(MAX_FRAGMENT_WORDS, len(words)), 0, -1):
        fragment = " ".join(words[-n:])
        if len(fragment) < MIN_SUGGEST_CHARS:
            continue
        found = [t for t in terms if t.key != fragment and matches(t.key, fragment)]
        if found:
            found.sort(key=lambda t: (not t.key.startswith(fragment), -t.count))
            return _suggestions(" ".join(words[:-n]), found, limit)
    return []


def _suggestions(head: str, found: list[Term], limit: int) -> list[Suggestion]:
    seen: set[str] = set()
    out: list[Suggestion] = []
    for t in found:
        text = f"{head} {t.text}".strip()
        if text.lower() not in seen:
            seen.add(text.lower())
            out.append(Suggestion(text=text, kind=t.kind, count=t.count))
        if len(out) == limit:
            break
    return out


class SuggestService:
    def __init__(
        self, repo: SearchRepository, skills: SkillRepository, vocabulary: Vocabulary
    ) -> None:
        self._repo = repo
        self._skills = skills
        self._vocabulary = vocabulary

    async def suggest(self, query: str) -> list[Suggestion]:
        """Up to MAX_SUGGESTIONS completions of `query`. Raises UpstreamError when the terms
        can't be read."""
        return complete(query, await self._vocabulary.terms(self._load))

    async def _load(self) -> list[Term]:
        started = time.monotonic()
        found = await self._repo.vocabulary()
        skill_ids = [b.value for b in found.get("skill", [])]
        names = {i: s.name for i, s in (await self._skills.get_many(skill_ids)).items()}
        terms = [
            Term(
                names.get(b.value, b.value) if kind == "skill" else b.value,
                SuggestionKind(kind),
                b.count,
            )
            for kind, buckets in found.items()
            for b in buckets
        ]
        latency_ms = round((time.monotonic() - started) * 1000)
        logger.info("suggest.loaded", extra={"terms": len(terms), "latency_ms": latency_ms})
        return terms
