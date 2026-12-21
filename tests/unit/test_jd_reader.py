import pytest

from app.core.limits import MAX_POSTING_TITLE_LEN
from app.services.jd_reader import RulesJdReader, split_parts
from app.services.kb_service import KbService
from tests.fakes.fake_resume_repository import FakeResumeRepository
from tests.fakes.fake_search_repository import FakeSearchRepository
from tests.fakes.fake_skill_repository import FakeKbCandidateRepository, FakeSkillRepository

JD = """Senior Backend Engineer
Location: Austin, TX (hybrid)

About the role:
We build payment systems in Python.

Requirements:
- 5+ years building APIs with Python and PostgreSQL
- Docker and Kubernetes in production
- AWS certified (Solutions Architect)

Nice to have:
- Kafka
- Terraform, Azure certification
Experience with React is a plus.
"""


@pytest.fixture
def reader() -> RulesJdReader:
    kb = KbService(FakeSkillRepository(), FakeKbCandidateRepository(), FakeResumeRepository())
    return RulesJdReader(kb, FakeSearchRepository([], places={"austin tx", "austin"}))


async def test_reads_title_skills_years_place_and_certs(reader: RulesJdReader) -> None:
    r = await reader.read(JD)
    assert r.title == "Senior Backend Engineer"
    assert (r.min_years, r.max_years) == (5, None)
    assert r.skills == ["python", "postgresql", "docker", "kubernetes", "aws"]
    # nice-to-haves: the section, and a line saying "a plus"; a certification there is
    # only a bonus skill, since certifications filter
    assert r.nice_to_have == ["kafka", "terraform", "azure", "react"]
    assert r.locations == ["austin tx"] and r.certifications == ["aws"]


async def test_seniority_in_the_title_gives_years_and_unknown_places_are_ignored(
    reader: RulesJdReader,
) -> None:
    r = await reader.read("Title: Lead Data Engineer\nLocated in Narnia\nSpark and SQL")
    assert r.title == "Lead Data Engineer"
    assert (r.min_years, r.max_years) == (8, None)
    assert r.locations == [] and r.nice_to_have == [] and r.certifications == []
    assert "data" not in r.skills  # a category, not a skill to require


async def test_years_range_and_no_title_for_a_long_first_line(reader: RulesJdReader) -> None:
    text = "We are a fast growing company looking for someone great to join us today\n3-5 years"
    r = await reader.read(text)
    assert r.title is None and (r.min_years, r.max_years) == (3, 5) and r.skills == []


def test_headings_switch_sections_but_short_content_lines_do_not() -> None:
    parts = split_parts("Dev\nPreferred qualifications\nGo\nRust\nResponsibilities:\nShip code")
    assert parts.preferred == ["Preferred qualifications", "Go", "Rust"]
    assert parts.required == ["Dev", "Responsibilities:", "Ship code"]
    assert split_parts("").title is None
    assert len(split_parts("x" * 500).title or "") == MAX_POSTING_TITLE_LEN  # cut to fit
    long = split_parts("Title: " + "y" * 500)
    assert long.title is not None and len(long.title) == MAX_POSTING_TITLE_LEN
