"""Rule-based extractor: offline, free, instant. Used in local/mock and as the fallback
when no LLM is configured.

It understands common one-line formats ("Title, Company, Jan 2020 - Present"), not
free-form prose, so it is noticeably less complete than the LLM on real resumes.
"""

import re
from datetime import date

from app.models.resume import (
    Certification,
    Education,
    Job,
    NewResume,
    Project,
    ResumeSections,
    SpokenLanguage,
)
from app.services.kb_core import find_skills

_MONTH_NAMES = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
_MONTHS = {m: i for i, m in enumerate(_MONTH_NAMES, 1)}
_DATE = r"(?:([A-Za-z]{3})[a-z]*\.?\s+)?(\d{4})"
_JOB = re.compile(rf"^(.+?),\s*(.+?),\s*{_DATE}\s*[-–]\s*(?:{_DATE}|present|current)\s*$", re.I)
_EDU = re.compile(r"^(?:(\w+)\s+)?(.+?),\s*(.+?),\s*(\d{4})\s*$")
_YEAR_SUFFIX = re.compile(r"\s*\((\d{4})\)\s*$")
_LANG = re.compile(r"^([A-Za-z ]+?)\s*(?:\(([^)]+)\))?$")
_LOCATION = re.compile(r"^[A-Z][A-Za-z .]+,\s*[A-Z]{2}$|^Remote$")
_BULLET = re.compile(r"^[-•*·]\s+(.+)$")
_SKILL_SEPARATORS = re.compile(r"[,;|•·\n]+")
_TODAY = date(2026, 12, 1)  # fixed "now" keeps years_experience deterministic in tests


def _to_date(month: str | None, year: str | None) -> date | None:
    if not year:
        return None
    return date(int(year), _MONTHS.get((month or "jan")[:3].lower(), 1), 1)


def _lines(text: str | None) -> list[str]:
    return [line.strip() for line in (text or "").splitlines() if line.strip()]


def parse_jobs(text: str | None) -> list[Job]:
    """Jobs from "Title, Company, Jan 2020 - Present" lines; the bullet lines under one
    ("- ...", "• ...") are its bullets."""
    jobs: list[Job] = []
    for line in _lines(text):
        if m := _JOB.match(line):
            title, company, sm, sy, em, ey = m.groups()
            jobs.append(
                Job(title=title, company=company, start=_to_date(sm, sy), end=_to_date(em, ey))
            )
        elif jobs and (b := _BULLET.match(line)):
            jobs[-1].bullets.append(b.group(1))
    return jobs


def parse_education(text: str | None) -> list[Education]:
    out = []
    for line in _lines(text):
        if m := _EDU.match(line):
            degree, field, school, year = m.groups()
            out.append(Education(degree=degree, field=field, school=school, year=int(year)))
    return out


def parse_certifications(text: str | None) -> list[Certification]:
    out = []
    for line in _lines(text):
        year = _YEAR_SUFFIX.search(line)
        out.append(
            Certification(
                name=_YEAR_SUFFIX.sub("", line), year=int(year.group(1)) if year else None
            )
        )
    return out


def parse_projects(text: str | None) -> list[Project]:
    out = []
    for line in _lines(text):
        name, _, description = line.partition(":")
        desc = description.strip() or None
        out.append(Project(name=name.strip(), description=desc, skills=find_skills(desc or "")))
    return out


def parse_languages(text: str | None) -> list[SpokenLanguage]:
    return [
        SpokenLanguage(language=m.group(1).strip(), level=m.group(2))
        for line in _lines(text)
        if (m := _LANG.match(line))
    ]


def skill_terms(sections: ResumeSections, text: str) -> list[str]:
    """Every listed term from the skills section (known or not, so new ones reach the
    knowledge base's review queue); without one, known skills found in the whole text."""
    if sections.skills:
        terms = (t.strip() for t in _SKILL_SEPARATORS.split(sections.skills))
        return list(dict.fromkeys(t for t in terms if t))
    return find_skills(text)


def years_of_experience(jobs: list[Job]) -> float | None:
    starts = [j.start for j in jobs if j.start]
    if not starts:
        return None
    first = min(starts)
    return round((_TODAY.year - first.year) + (_TODAY.month - first.month) / 12, 1)


def _header(text: str) -> tuple[str, str | None, str | None]:
    """Name, headline and location from the lines before the first section."""
    head = [line for line in _lines(text)[:6] if not line.startswith("[")]
    name = head[0] if head else "Unknown"
    location = next((line for line in head[1:] if _LOCATION.match(line)), None)
    headline = next((line for line in head[1:] if line != location), None)
    return name, headline, location


class HeuristicExtractor:
    async def extract(self, text: str, sections: ResumeSections) -> NewResume:
        name, headline, location = _header(text)
        skills = skill_terms(sections, text)
        jobs = parse_jobs(sections.experience)
        return NewResume(
            name=name,
            headline=headline,
            location=location,
            summary=sections.summary,
            skills=skills,
            jobs=jobs,
            years_experience=years_of_experience(jobs),
            education=parse_education(sections.education),
            certifications=parse_certifications(sections.certifications),
            projects=parse_projects(sections.projects),
            languages=parse_languages(sections.languages),
        )
