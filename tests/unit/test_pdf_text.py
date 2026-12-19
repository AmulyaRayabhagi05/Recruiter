import pytest

from app.core.errors import UnsupportedFileError
from app.core.limits import MAX_PDF_PAGES
from app.services.pdf_text import extract_text, looks_like_pdf
from tests.fakes.pdf_builder import build_pdf


def test_pdf_signature_detected_from_bytes_not_name() -> None:
    assert looks_like_pdf(build_pdf("hi"))
    assert looks_like_pdf(b"\n\n%PDF-1.7 junk")  # header may follow a little junk
    assert not looks_like_pdf(b"MZ\x90\x00 this is a renamed .exe")
    assert not looks_like_pdf(b"x" * 2000 + b"%PDF-")  # outside the first 1 KB


def test_extract_text_round_trips_lines() -> None:
    assert extract_text(build_pdf("Jane Doe\nSkills\nPython (3.12)")) == (
        "Jane Doe\nSkills\nPython (3.12)"
    )


def test_page_limit() -> None:
    extract_text(build_pdf("x", pages=MAX_PDF_PAGES))
    with pytest.raises(UnsupportedFileError, match="more than"):
        extract_text(build_pdf("x", pages=MAX_PDF_PAGES + 1))


def test_no_text_layer_is_rejected() -> None:
    with pytest.raises(UnsupportedFileError, match="no text layer"):
        extract_text(build_pdf("   "))


def test_garbage_after_signature_is_rejected() -> None:
    with pytest.raises(UnsupportedFileError, match="could not be read"):
        extract_text(b"%PDF-1.4\nnot really a pdf")


def test_encrypted_pdf_is_rejected() -> None:
    import io

    from pypdf import PdfReader, PdfWriter

    writer = PdfWriter(clone_from=PdfReader(io.BytesIO(build_pdf("secret"))))
    writer.encrypt(user_password="pw", algorithm="RC4-128")  # noqa: S106 (test fixture)
    out = io.BytesIO()
    writer.write(out)
    with pytest.raises(UnsupportedFileError, match="password"):
        extract_text(out.getvalue())
