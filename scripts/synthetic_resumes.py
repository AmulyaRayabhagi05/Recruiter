"""Deterministic fake resumes for seeding, benchmarks and integration tests.

No real people: names, companies and schools are built from small word lists. The same
`seed` always gives the same resumes, so benchmark runs are comparable.
"""

import random
from datetime import date

from app.models.resume import Education, Job, NewResume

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
# skill -> its knowledge-base categories (a stand-in until the real KB lands in Phase 5)
SKILLS = {
    "aws": ["cloud"], "gcp": ["cloud"], "azure": ["cloud"], "python": ["programming"],
    "java": ["programming"], "go": ["programming"], "typescript": ["programming", "frontend"],
    "react": ["frontend"], "fastapi": ["backend"], "spring": ["backend"], "docker": ["devops"],
    "kubernetes": ["devops", "cloud"], "terraform": ["devops", "cloud"], "postgresql": ["database"],
    "mongodb": ["database"], "spark": ["data"], "airflow": ["data"], "pytorch": ["ml"],
}  # fmt: skip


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


def make_resume(rng: random.Random, n: int) -> NewResume:
    skills = rng.sample(sorted(SKILLS), rng.randint(3, 7))
    jobs = _jobs(rng)
    first_start = min(j.start for j in jobs if j.start)
    return NewResume(
        external_id=f"SYN-{n:06d}",
        name=f"{rng.choice(FIRST)} {rng.choice(LAST)}",
        headline=jobs[0].title,
        location=rng.choice(CITIES),
        years_experience=round(2026 - first_start.year + first_start.month / 12, 1),
        summary=f"{jobs[0].title} experienced with {', '.join(skills[:3])}.",
        skills=skills,
        skill_categories=sorted({c for s in skills for c in SKILLS[s]}),
        jobs=jobs,
        education=[
            Education(
                school=rng.choice(SCHOOLS),
                degree=rng.choice(DEGREES),
                field=rng.choice(FIELDS),
                year=first_start.year - rng.randint(0, 2),
            )
        ],
    )


def generate(count: int, seed: int = 42) -> list[NewResume]:
    rng = random.Random(seed)  # noqa: S311  (test data, not security)
    return [make_resume(rng, n) for n in range(count)]
