from datetime import date

from app.adapters.heuristic_extractor import (
    HeuristicExtractor,
    parse_certifications,
    parse_jobs,
    years_of_experience,
)
from app.services.resume_parser import redact_contact, split_sections
from tests.fakes.sample_resume import SAMPLE_TEXT


async def test_extracts_every_section_from_sample() -> None:
    text = redact_contact(SAMPLE_TEXT)
    r = await HeuristicExtractor().extract(text, split_sections(text))
    assert (r.name, r.headline, r.location) == ("Jane Doe", "Senior Backend Engineer", "Dallas, TX")
    # Terms as listed; the knowledge base maps them to ids (and categories) afterwards.
    assert r.skills == ["Python", "AWS", "Docker", "k8s", "Postgres"]
    assert [(j.company, j.start, j.end) for j in r.jobs] == [
        ("Acme Corp", date(2021, 3, 1), None),
        ("Initech", date(2018, 6, 1), date(2021, 2, 1)),
    ]
    assert r.years_experience == 8.5
    assert r.education[0].model_dump() == {
        "school": "UT Dallas", "degree": "BS", "field": "Computer Science", "year": 2018,
    }  # fmt: skip
    assert r.certifications[0].name == "AWS Certified Solutions Architect"
    assert r.certifications[0].year == 2023
    assert r.projects[0].name == "Resume search"
    assert r.projects[0].skills == ["fastapi", "mongodb"]
    assert [(lang.language, lang.level) for lang in r.languages] == [
        ("English", "native"),
        ("Spanish", "professional"),
    ]
    assert r.contact is None  # contact is the caller's job, not the extractor's


async def test_without_a_skills_section_known_skills_are_found_in_text() -> None:
    text = "Jane\nBuilt services in Golang on K8s."
    r = await HeuristicExtractor().extract(text, split_sections(text))
    assert r.skills == ["go", "kubernetes"]


async def test_empty_text_still_gives_a_resume() -> None:
    r = await HeuristicExtractor().extract("", split_sections(""))
    assert r.name == "Unknown"
    assert r.jobs == [] and r.years_experience is None


def test_unparseable_lines_are_skipped_not_guessed() -> None:
    assert parse_jobs("did many things\nDev, X, 2020 - 2021") == parse_jobs("Dev, X, 2020 - 2021")
    assert parse_certifications("CKA")[0].year is None
    assert years_of_experience([]) is None


def test_bullets_under_a_job_belong_to_it() -> None:
    text = "\n".join(
        ["- before any job", "Dev, X, 2020 - 2021", "- Built the API", "• Cut costs 20%"]
        + ["QA, Y, 2018 - 2020", "* Wrote tests"]
    )
    jobs = parse_jobs(text)
    assert [j.bullets for j in jobs] == [["Built the API", "Cut costs 20%"], ["Wrote tests"]]
