from app.services.resume_text import MAX_EMBED_CHARS, embedding_text
from app.services.starter_skills import categories_for, find_skills, normalize_skills
from tests.fakes.fake_resume_repository import new_resume


def test_find_skills_maps_aliases_in_first_seen_order() -> None:
    assert find_skills("K8s, Golang and Amazon Web Services; also AWS") == [
        "kubernetes",
        "go",
        "aws",
    ]


def test_find_skills_prefers_longest_and_respects_word_boundaries() -> None:
    assert find_skills("Apache Spark, gopher, react.js") == ["spark", "react"]


def test_normalize_skills() -> None:
    assert normalize_skills([" K8s", "kubernetes", "", "  ", "Postgres", "Rust"]) == [
        "kubernetes",
        "postgresql",
        "rust",
    ]


def test_categories_for_is_sorted_and_unique() -> None:
    assert categories_for(["kubernetes", "aws", "unknown"]) == ["cloud", "devops"]


def test_embedding_text_has_no_contact_and_is_capped() -> None:
    r = new_resume(
        headline="Engineer",
        skills=["aws"],
        jobs=[{"company": "Acme", "title": "Dev"}],
        certifications=[{"name": "CKA"}],
        projects=[{"name": "P", "description": "x" * 5000}],
        contact={"email": "a@b.com", "phone": "+1 214 555 0100"},
    )
    text = embedding_text(r)
    assert text.startswith("Engineer\nSkills: aws\nDev at Acme\nCKA\nP: x")
    assert "a@b.com" not in text and "555" not in text
    assert len(text) == MAX_EMBED_CHARS
