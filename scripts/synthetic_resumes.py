"""Deterministic fake resumes for seeding, benchmarks and integration tests.

No real people: names, companies and schools are built from small word lists. The same
`seed` always gives the same resumes, so benchmark runs are comparable.
"""

import random
from datetime import date

from app.models.resume import (
    Certification,
    Contact,
    Education,
    Job,
    NewResume,
    Project,
    SpokenLanguage,
    evidence_text,
    title_levels,
)
from app.models.skill import Skill, SkillKind
from app.services.kb_core import core_skills, tags_for
from app.services.kb_graph import ngram_keys
from app.services.kb_service import categories_named, evidence, skill_terms
from app.services.resume_parser import redact_contact, split_sections

FIRST = [
    "Ava",
    "Ben",
    "Chen",
    "Dana",
    "Eli",
    "Fatima",
    "Gus",
    "Hana",
    "Ivan",
    "Jia",
    "Kofi",
    "Lena",
    "Mo",
    "Nia",
    "Omar",
    "Priya",
    "Quinn",
    "Ravi",
    "Sara",
    "Tom",
]
LAST = [
    "Ahmed",
    "Brown",
    "Chen",
    "Diaz",
    "Evans",
    "Fischer",
    "Garcia",
    "Ito",
    "Jones",
    "Kim",
    "Lopez",
    "Mehta",
    "Novak",
    "Okafor",
    "Patel",
    "Rossi",
    "Singh",
    "Tanaka",
    "Ueda",
    "Wong",
]
COMPANIES = [
    "Acme",
    "Globex",
    "Initech",
    "Umbrella",
    "Hooli",
    "Vandelay",
    "Stark",
    "Wayne",
    "Wonka",
    "Cyberdyne",
    "Tyrell",
    "Soylent",
    "Aperture",
    "Oscorp",
    "Pied-Piper",
]
TITLES = [
    "Software Engineer",
    "Backend Engineer",
    "Data Engineer",
    "DevOps Engineer",
    "Frontend Developer",
    "Data Scientist",
    "Cloud Architect",
    "QA Engineer",
    "Product Manager",
    "SRE",
]
CITIES = [
    "Dallas, TX",
    "Austin, TX",
    "Seattle, WA",
    "New York, NY",
    "Chicago, IL",
    "Denver, CO",
    "Remote",
]
SCHOOLS = ["UT Dallas", "UT Austin", "Texas A&M", "Georgia Tech", "UIUC", "Purdue", "ASU"]
DEGREES = ["BS", "MS", "BA", "PhD"]
FIELDS = [
    "Computer Science",
    "Information Systems",
    "Electrical Engineering",
    "Mathematics",
    "Data Science",
]
# certification -> the skill it proves
CERTS = {
    "AWS Certified Solutions Architect - Associate": "aws",
    "Google Cloud Professional Cloud Architect": "gcp",
    "Microsoft Certified: Azure Fundamentals": "azure",
    "Certified Kubernetes Administrator (CKA)": "kubernetes",
    "HashiCorp Certified: Terraform Associate": "terraform",
}
LANGUAGES = ["Spanish", "Hindi", "Mandarin", "French", "Arabic", "Telugu", "German"]
LEVELS = ["native", "fluent", "professional", "basic"]


def _jobs(rng: random.Random) -> list[Job]:
    jobs, year = [], 2026
    for i in range(rng.randint(1, 4)):
        start = year - rng.randint(1, 4)
        jobs.append(
            Job(
                company=rng.choice(COMPANIES),
                title=rng.choice(TITLES),
                start=date(start, rng.randint(1, 12), 1),
                end=None if i == 0 else date(year, rng.randint(1, 12), 1),
            )
        )
        year = start
    return jobs


def _skill_ids() -> list[str]:
    return sorted(i for i, s in core_skills().items() if s.kind is SkillKind.SKILL)


def _core_by_term() -> dict[str, Skill]:
    return {k: s for s in core_skills().values() for k in skill_terms(s)}


def make_resume(rng: random.Random, n: int) -> NewResume:
    skills = rng.sample(_skill_ids(), rng.randint(3, 7))
    ancestors, categories = tags_for(skills)
    jobs = _jobs(rng)
    first_start = min(j.start for j in jobs if j.start)
    first, last = rng.choice(FIRST), rng.choice(LAST)
    certs = [name for name, skill in CERTS.items() if skill in skills and rng.random() < 0.6]
    project_skills = rng.sample(skills, min(2, len(skills)))
    resume = NewResume(
        external_id=f"SYN-{n:06d}",
        name=f"{first} {last}",
        headline=jobs[0].title,
        location=rng.choice(CITIES),
        years_experience=round(2026 - first_start.year + first_start.month / 12, 1),
        summary=f"{jobs[0].title} experienced with {', '.join(skills[:3])}.",
        skills=skills,
        skill_categories=categories,
        skill_ancestors=ancestors,
        jobs=jobs,
        education=[
            Education(
                school=rng.choice(SCHOOLS),
                degree=rng.choice(DEGREES),
                field=rng.choice(FIELDS),
                year=first_start.year - rng.randint(0, 2),
            )
        ],
        # example.com and 555-01xx are reserved for fiction: no real person is reachable.
        contact=Contact(
            email=f"{first}.{last}{n}@example.com".lower(),
            phone=f"+1 214 555 {n % 100:04d}",
            links=[f"https://github.com/example-{n}"],
        ),
        certifications=[
            Certification(name=c, year=rng.randint(first_start.year, 2026), skills=[CERTS[c]])
            for c in certs
        ],
        projects=[
            Project(
                name=f"{project_skills[0].title()} toolkit",
                description=f"Internal tool built with {' and '.join(project_skills)}.",
                skills=project_skills,
            )
        ],
        languages=[SpokenLanguage(language="English", level="native")]
        + [SpokenLanguage(language=rng.choice(LANGUAGES), level=rng.choice(LEVELS))]
        * rng.randint(0, 1),
    )
    sections = split_sections(redact_contact(to_text(resume)))
    text = evidence_text((j.title for j in jobs), sections, resume.projects)
    listed = [core_skills()[i] for i in skills]
    shown, shown_ancestors, strength = evidence(
        listed, text, always=[core_skills()[i] for i in project_skills]
    )
    titles = {j.title: ngram_keys(j.title) for j in jobs}
    return resume.model_copy(
        update={
            "titles": title_levels(jobs, categories_named(titles, _core_by_term())),
            "sections": sections,
            "evidenced_skills": shown,
            "evidenced_ancestors": shown_ancestors,
            "category_strength": strength,
        }
    )


def to_text(r: NewResume) -> str:
    """The resume as a plain-text document with headings, as a PDF would contain it."""
    contact = r.contact or Contact()
    lines = [r.name, r.headline or "", r.location or "", contact.email or "", contact.phone or ""]
    lines += contact.links
    lines += ["", "Summary", r.summary or "", "", "Experience"]
    for i, j in enumerate(r.jobs):
        end = f"{j.end:%b %Y}" if j.end else "Present"
        lines.append(f"{j.title}, {j.company}, {j.start:%b %Y} - {end}")
        # Each job shows one skill in use, so some listed skills have evidence and others
        # don't: the difference the ATS-style score is built on.
        if i < len(r.skills):
            lines.append(f"- Delivered production work using {r.skills[i]}.")
    lines += ["", "Education"]
    lines += [f"{e.degree} {e.field}, {e.school}, {e.year}" for e in r.education]
    lines += ["", "Skills", ", ".join(r.skills)]
    if r.projects:
        lines += ["", "Projects"] + [f"{p.name}: {p.description}" for p in r.projects]
    if r.certifications:
        lines += ["", "Certifications"] + [f"{c.name} ({c.year})" for c in r.certifications]
    lines += ["", "Languages"] + [f"{lang.language} ({lang.level})" for lang in r.languages]
    return "\n".join(lines)


def generate(count: int, seed: int = 42) -> list[NewResume]:
    rng = random.Random(seed)  # noqa: S311  (test data, not security)
    return [make_resume(rng, n) for n in range(count)]
