"""Deterministic resume parsing: contact details, redaction and section splitting.

Rules instead of the LLM for these on purpose: regexes find emails and phone numbers
more reliably than a model, cost nothing, and let us **remove** contact details
before any text leaves the app.
"""

import re

from app.models.resume import Contact, ResumeSections

_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_PHONE = re.compile(r"\+?\(?\d[\d\s().-]{7,}\d")
_LINK = re.compile(r"(?:https?://|www\.)\S+|(?:linkedin\.com|github\.com)/\S+", re.I)
_MIN_PHONE_DIGITS, _MAX_PHONE_DIGITS = 10, 15  # filters out dates like "2019 - 2021"

# section field -> heading words that introduce it (a line that is only the heading)
_HEADINGS: dict[str, tuple[str, ...]] = {
    "summary": ("summary", "professional summary", "profile", "about", "about me", "objective"),
    "experience": (
        "experience",
        "work experience",
        "professional experience",
        "employment",
        "employment history",
        "work history",
    ),
    "education": ("education", "academic background"),
    "skills": ("skills", "technical skills", "core competencies", "technologies"),
    "projects": ("projects", "personal projects", "selected projects"),
    "certifications": ("certifications", "certificates", "licenses & certifications"),
    "languages": ("languages", "spoken languages"),
}
_HEADING_TO_FIELD = {h: f for f, hs in _HEADINGS.items() for h in hs}


def find_contact(text: str) -> Contact:
    phones = [
        m.strip()
        for m in _PHONE.findall(text)
        if _MIN_PHONE_DIGITS <= sum(c.isdigit() for c in m) <= _MAX_PHONE_DIGITS
    ]
    links = [m.rstrip(".,;)") for m in _LINK.findall(text)]
    emails = _EMAIL.findall(text)
    return Contact(
        email=emails[0] if emails else None,
        phone=phones[0] if phones else None,
        links=list(dict.fromkeys(links)),
    )


def redact_contact(text: str) -> str:
    """Remove emails, phone numbers and links (PII) before text goes to the LLM."""
    text = _EMAIL.sub("[email]", text)
    text = _LINK.sub("[link]", text)
    return _PHONE.sub(
        lambda m: (
            "[phone]" if sum(c.isdigit() for c in m.group()) >= _MIN_PHONE_DIGITS else m.group()
        ),
        text,
    )


def _heading_field(line: str) -> str | None:
    key = line.strip().rstrip(":").strip().lower()
    return _HEADING_TO_FIELD.get(key)


def split_sections(text: str) -> ResumeSections:
    """Raw text under each recognised heading. Text before the first heading (name,
    contact) is dropped; with no headings at all, everything goes to `other`."""
    current: str | None = None
    parts: dict[str, list[str]] = {}
    for line in text.splitlines():
        field = _heading_field(line)
        if field:
            current = field
            continue
        if current:
            parts.setdefault(current, []).append(line)
    if not parts:
        return ResumeSections(other=text.strip() or None)
    return ResumeSections(**{k: "\n".join(v).strip() or None for k, v in parts.items()})
