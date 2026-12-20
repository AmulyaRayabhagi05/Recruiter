from app.services.resume_text import (
    EMBEDDING_TEXT_VERSION,
    MAX_EMBED_CHARS,
    embedding_text,
    vector_tag,
)
from tests.fakes.fake_resume_repository import new_resume

JOBS = [{"title": "Backend Engineer", "company": "Acme"}]


def test_reads_the_work_not_the_skills_list() -> None:
    r = new_resume(
        headline="Platform engineer",
        skills=["kubernetes", "terraform"],
        jobs=JOBS,
        sections={"experience": "Backend Engineer, Acme\n- Moved billing to AWS Lambda"},
        certifications=[{"name": "AWS Solutions Architect"}],
    )
    text = embedding_text(r)
    assert text.splitlines()[0] == "Platform engineer"
    assert "Moved billing to AWS Lambda" in text
    assert "AWS Solutions Architect" in text
    assert "terraform" not in text  # listed only, never shown in the work


def test_without_section_text_falls_back_to_jobs_and_projects() -> None:
    r = new_resume(jobs=JOBS, projects=[{"name": "Ledger", "description": "Event sourcing"}])
    assert embedding_text(r) == "Backend Engineer at Acme\nLedger: Event sourcing"


def test_leaves_out_contact_details() -> None:
    r = new_resume(jobs=JOBS, contact={"email": "ada@example.com", "phone": "555-0100"})
    assert "ada@example.com" not in embedding_text(r)
    assert "555-0100" not in embedding_text(r)


def test_is_capped() -> None:
    r = new_resume(sections={"experience": "x" * (MAX_EMBED_CHARS + 50)})
    assert len(embedding_text(r)) == MAX_EMBED_CHARS


def test_vector_tag_names_model_and_recipe() -> None:
    assert vector_tag("m") == f"m#text-v{EMBEDDING_TEXT_VERSION}"
