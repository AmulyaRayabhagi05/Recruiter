"""Reads a pasted job description into requirements a recruiter can check and edit.

Rules + the knowledge base (the user's choice, 2026-12-20), with an LLM first when one is
configured: the rules run in milliseconds and cost nothing, so matching works offline and
when the LLM's free quota runs out. What the rules read:

- **title**: a "Title:" line, else the first short line.
- **required vs nice-to-have**: lines under a "Nice to have / Preferred / Bonus" heading,
  or a line saying "a plus" / "preferred" / "bonus", are nice-to-haves; the rest required.
- **skills**: the knowledge base's skills named in each part (categories left out: "data"
  in "data pipelines" is not a skill to require).
- **years**: the first "5+ years" / "3-5 years" phrase, else the title's seniority band.
- **places**: "based in / located in X" when some resume's location contains X.
- **certifications**: "AWS certified" in the required part; in the nice-to-have part a
  certification is only a bonus skill, since certifications filter.
"""

import re
from dataclasses import dataclass, field

from app.core.limits import MAX_FILTER_VALUES, MAX_POSTING_TITLE_LEN
from app.interfaces.search_repository import SearchRepository
from app.models.posting import Requirements
from app.models.skill import SkillKind
from app.services.kb_graph import ngram_keys, term_key
from app.services.kb_service import KbService
from app.services.query_phrases import (
    cert_spans,
    cert_subject,
    place_candidates,
    read_seniority,
    read_years,
)

_PREFERRED = re.compile(
    r"\b(nice to have|nice-to-have|preferred|bonus|a plus|desired|desirable|good to have)\b",
    re.IGNORECASE,
)
# A heading: a line ending in ":", or a short one naming a section ("What you'll bring").
# Not any short line: "Kafka" under "Nice to have" must stay a nice-to-have.
_HEADING_MAX_WORDS = 6
_HEADING_WORDS = re.compile(
    r"\b(requirements?|qualifications?|responsibilities|about|what you|you will|you'll|must"
    r"|skills|experience|nice|preferred|bonus|benefits|who you are|the role|plus)\b",
    re.IGNORECASE,
)
# In a long description "in" is everywhere ("experience in python"), so only these mark a
# place, unlike a search query.
_PLACE_MARKERS = re.compile(r"\b(?:based in|located in|location|onsite in|on site in)\s+")
_TITLE_LABEL = re.compile(r"^\s*(?:job\s+)?(?:title|role|position)\s*[:\-]\s*(.+)$", re.I)
_TITLE_MAX_WORDS = 10
_BULLET = re.compile(r"^\s*[-•*·]\s*")


@dataclass
class Parts:
    title: str | None = None
    required: list[str] = field(default_factory=list)
    preferred: list[str] = field(default_factory=list)


def _is_heading(line: str) -> bool:
    if line.endswith(":"):
        return True
    # A sentence ("Experience with React is a plus.") is content, not a heading.
    short = len(line.split()) <= _HEADING_MAX_WORDS and not _BULLET.match(line)
    short = short and not line.endswith(".")
    return short and bool(_HEADING_WORDS.search(line))


def _title(lines: list[str]) -> str | None:
    for line in lines:
        if found := _TITLE_LABEL.match(line):
            return found.group(1).strip()[:MAX_POSTING_TITLE_LEN]
    first = lines[0] if lines else ""
    return first[:MAX_POSTING_TITLE_LEN] if 0 < len(first.split()) <= _TITLE_MAX_WORDS else None


def split_parts(text: str) -> Parts:
    """The title, then each line sorted into required or nice-to-have."""
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    parts = Parts(title=_title(lines))
    in_preferred = False
    for line in lines:
        if _is_heading(line):
            # A heading switches the section: on for "Nice to have", off for any other.
            in_preferred = bool(_PREFERRED.search(line))
        target = parts.preferred if in_preferred or _PREFERRED.search(line) else parts.required
        target.append(_BULLET.sub("", line))
    return parts


def _years(text: str, title: str | None) -> tuple[float | None, float | None]:
    low, high, _ = read_years(term_key(text))
    if low is not None or high is not None:
        return low, high
    _, band, _, _ = read_seniority(term_key(title or ""))
    return band if band else (None, None)


def _unique(values: list[str]) -> list[str]:
    return list(dict.fromkeys(values))[:MAX_FILTER_VALUES]


class RulesJdReader:
    """Requirements from a job description by rules and the KB (no outside service)."""

    def __init__(self, kb: KbService, places: SearchRepository) -> None:
        self._kb = kb
        self._places = places

    async def read(self, text: str) -> Requirements:
        parts = split_parts(text)
        required_text, preferred_text = " \n ".join(parts.required), " \n ".join(parts.preferred)
        required = await self._skills(f"{parts.title or ''} \n {required_text}")
        certs = await self._certs(required_text)
        preferred = await self._skills(preferred_text) + await self._certs(preferred_text)
        low, high = _years(text, parts.title)
        place = await self._place(text)
        return Requirements(
            title=parts.title,
            min_years=low,
            max_years=high,
            skills=_unique(required),
            nice_to_have=_unique([s for s in preferred if s not in required]),
            locations=[place] if place else [],
            certifications=_unique(certs),
        )

    async def _place(self, text: str) -> str | None:
        candidates = place_candidates(term_key(text), _PLACE_MARKERS)
        return await self._places.known_place(candidates) if candidates else None

    async def _skills(self, text: str) -> list[str]:
        if not text.strip():
            return []
        found, _ = await self._kb.read_query(text)
        return [s.id for s in found if s.kind is not SkillKind.CATEGORY]

    async def _certs(self, text: str) -> list[str]:
        """KB ids of the skills named next to "certified" / "certification"."""
        spans = cert_spans(term_key(text))
        if not spans:
            return []
        grams = [g for s in spans for g in ngram_keys(f"{s.before} {s.after}")]
        known = await self._kb.lookup(grams)
        return [known[t].id for s in spans if (t := cert_subject(s, set(known)))]
