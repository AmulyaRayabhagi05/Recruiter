"""Phrases an NLP query carries beyond skills and words: years, seniority, places, certs.

The user's rule (2026-12-20): **numbers, places and certifications filter; fuzzy words
only score**. "5+ years", "in Austin" and "AWS certified" become filters (shown back in
`understood`). "Senior" never hides anyone: it scores years against a band (junior 0-2,
mid 2-5, senior 5+, lead/staff/principal 8+) and looks for the word in job titles.

Rules (regular expressions over the normalised query), not an LLM: they run in
microseconds, and the user ruled out an LLM in the search path. Everything here is pure;
the service checks places and certifications against the data and the knowledge base.
"""

import re
from dataclasses import dataclass, field
from typing import NamedTuple

from app.core.limits import MAX_PLACE_WORDS, MAX_YEARS

_NUM = r"(\d+(?:\.\d+)?)"
_YEARS = r"\s*\+?\s*(?:years?|yrs?)\b"
# Most specific first: "3 to 5 years" must not be read as "5 years".
_YEAR_RULES: list[tuple[re.Pattern[str], str]] = [
    (re.compile(rf"\b{_NUM}\s+(?:to\s+)?{_NUM}{_YEARS}"), "range"),  # "3-5" arrives as "3 5"
    (re.compile(rf"\b(?:at least|minimum|min|over|more than)\s+{_NUM}{_YEARS}"), "min"),
    (re.compile(rf"\b(?:under|less than|up to|at most|maximum|max|below)\s+{_NUM}{_YEARS}"), "max"),
    (re.compile(rf"\b{_NUM}{_YEARS}"), "min"),  # "5+ years", "5 years": at least
]

Band = tuple[float, float | None]
SENIORITY: dict[str, tuple[str, Band]] = {
    "junior": ("junior", (0, 2)),
    "jr": ("junior", (0, 2)),
    "entry": ("junior", (0, 2)),
    "mid": ("mid", (2, 5)),
    "intermediate": ("mid", (2, 5)),
    "senior": ("senior", (5, None)),
    "sr": ("senior", (5, None)),
    "lead": ("lead", (8, None)),
    "staff": ("lead", (8, None)),
    "principal": ("lead", (8, None)),
}
_LEVEL_WORD = re.compile(r"\b(entry|mid)\s+level\b")  # "entry-level" arrives as "entry level"
_PLACE_MARKER = re.compile(r"\b(?:based in|located in|in|near)\s+")
_CERT_MARKER = re.compile(r"\b(?:certified(?:\s+in)?|certifications?|certs?)\b")


@dataclass(frozen=True)
class Phrases:
    text: str  # the query with years and seniority words taken out
    min_years: float | None = None
    max_years: float | None = None
    seniority: str | None = None
    band: Band | None = None
    title_words: list[str] = field(default_factory=list)  # seniority words, judged in titles


class CertSpan(NamedTuple):
    """The words around a "certified" marker: the subject is next to it on either side."""

    before: str
    after: str


def _tidy(text: str) -> str:
    return " ".join(text.split())


def read_years(text: str) -> tuple[float | None, float | None, str]:
    """(min, max, text without the phrase). The first years phrase wins; a number above
    MAX_YEARS isn't years of experience, so it is left as words."""
    for rule, kind in _YEAR_RULES:
        found = rule.search(text)
        if not found:
            continue
        numbers = sorted(float(n) for n in found.groups())
        if numbers[-1] > MAX_YEARS:
            return None, None, text
        rest = _tidy(text[: found.start()] + " " + text[found.end() :])
        if kind == "range":
            return numbers[0], numbers[1], rest
        return (numbers[0], None, rest) if kind == "min" else (None, numbers[0], rest)
    return None, None, text


def read_seniority(text: str) -> tuple[str | None, Band | None, list[str], str]:
    """(level, years band, the words for title matching, text without them)."""
    text = _LEVEL_WORD.sub(r"\1", text)
    words = text.split()
    found = [w for w in words if w in SENIORITY]
    if not found:
        return None, None, [], text
    level, band = SENIORITY[found[0]]
    return level, band, found, " ".join(w for w in words if w not in SENIORITY)


def read_phrases(text: str) -> Phrases:
    """Years and seniority from a normalised query (see kb_graph.term_key)."""
    low, high, text = read_years(text)
    level, band, title_words, text = read_seniority(text)
    return Phrases(text, low, high, level, band, title_words)


def place_candidates(text: str, markers: re.Pattern[str] = _PLACE_MARKER) -> list[str]:
    """What might be a place after "in" / "near" (or other `markers`): the next
    1..MAX_PLACE_WORDS words, longest first. "python in austin texas" -> ["austin texas",
    "austin"]."""
    candidates: list[str] = []
    for marker in markers.finditer(text):
        words = text[marker.end() :].split()[:MAX_PLACE_WORDS]
        candidates += [" ".join(words[:n]) for n in range(len(words), 0, -1)]
    return list(dict.fromkeys(candidates))


# Parts of place names that are ordinary words on their own: alone they are never read as a
# place ("new grad" is not New York, "co-founder" not Colorado); with a neighbour they are.
NOT_PLACES_ALONE = frozenset(
    {"new", "san", "los", "las", "el", "la", "st", "saint", "fort", "port", "mount", "city"}
    | {"north", "south", "east", "west", "lake", "park", "beach", "springs", "falls"}
    | {"co", "me", "hi", "ok", "oh", "or", "in", "de", "ma", "pa", "al", "id"}
)


def place_runs(words: list[str]) -> list[str]:
    """Runs of words that might be a place, for a query with no "in" before it."""
    return [r for r in word_runs(words) if " " in r or r not in NOT_PLACES_ALONE]


def word_runs(words: list[str], longest: int = MAX_PLACE_WORDS) -> list[str]:
    """Every run of 1..`longest` neighbouring words, longest first, then in order:
    ["python", "austin", "tx"] -> ["python austin tx", "python austin", "austin tx", ...]."""
    runs = (
        " ".join(words[i : i + n])
        for n in range(min(longest, len(words)), 0, -1)
        for i in range(len(words) - n + 1)
    )
    return list(dict.fromkeys(runs))


def without_words(text: str, phrase: str) -> str:
    """`text` without the first run of `phrase`'s words, or else without each of them."""
    tokens, gone = text.split(), phrase.split()
    for i in range(len(tokens) - len(gone) + 1):
        if tokens[i : i + len(gone)] == gone:
            return " ".join(tokens[:i] + tokens[i + len(gone) :])
    return " ".join(t for t in tokens if t not in gone)


def without_place(text: str, place: str) -> str:
    pattern = rf"\b(?:based in|located in|in|near)\s+{re.escape(place)}\b"
    return _tidy(re.sub(pattern, " ", text, count=1))


def cert_spans(text: str) -> list[CertSpan]:
    """Up to three words each side of every "certified" / "certification" marker."""
    return [
        CertSpan(
            " ".join(text[: m.start()].split()[-3:]),
            " ".join(text[m.end() :].split()[:3]),
        )
        for m in _CERT_MARKER.finditer(text)
    ]


def without_cert_markers(text: str) -> str:
    # The marker word itself goes: as a keyword, "certified" would match every resume
    # with any certificate. The subject ("aws") stays, so it also counts as a skill.
    return _tidy(_CERT_MARKER.sub(" ", text))


def cert_subject(span: CertSpan, known: set[str]) -> str | None:
    """The known term right next to the marker, longest first: the end of the words
    before it ("aws certified"), else the start of the words after ("certified aws")."""
    before, after = span.before.split(), span.after.split()
    for n in range(len(before), 0, -1):
        if (term := " ".join(before[-n:])) in known:
            return term
    for n in range(len(after), 0, -1):
        if (term := " ".join(after[:n])) in known:
            return term
    return None
