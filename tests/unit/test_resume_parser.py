from app.services.resume_parser import find_contact, redact_contact, split_sections
from tests.fakes.sample_resume import SAMPLE_TEXT


def test_find_contact() -> None:
    c = find_contact(SAMPLE_TEXT)
    assert c.email == "jane.doe@example.com"
    assert c.phone == "+1 (214) 555-0147"
    assert c.links == ["https://github.com/janedoe"]


def test_find_contact_ignores_date_ranges_and_dedupes_links() -> None:
    c = find_contact("2019 - 2021\nlinkedin.com/in/x, linkedin.com/in/x.")
    assert c.phone is None
    assert c.email is None
    assert c.links == ["linkedin.com/in/x"]


def test_redact_removes_all_contact_details() -> None:
    redacted = redact_contact(SAMPLE_TEXT)
    for secret in ("jane.doe@example.com", "555-0147", "github.com/janedoe"):
        assert secret not in redacted
    assert "[email] | [phone] | [link]" in redacted
    assert "Mar 2021 - Present" in redacted  # dates survive


def test_split_sections_by_heading() -> None:
    s = split_sections(SAMPLE_TEXT)
    assert s.summary == "Backend engineer building APIs on AWS."
    assert s.experience is not None and s.experience.startswith("Senior Backend Engineer, Acme")
    assert s.languages == "English (native)\nSpanish (professional)"
    assert s.other is None
    assert "Jane Doe" not in (s.model_dump_json())  # header text is dropped


def test_split_sections_heading_variants() -> None:
    s = split_sections("WORK EXPERIENCE:\nDev, X, 2020 - 2021\n  Technical Skills  \nGo")
    assert s.experience == "Dev, X, 2020 - 2021"
    assert s.skills == "Go"


def test_split_sections_without_headings_keeps_everything_in_other() -> None:
    assert split_sections("just some text\nmore").other == "just some text\nmore"
    assert split_sections("   ").other is None
