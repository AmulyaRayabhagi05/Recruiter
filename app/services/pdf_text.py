"""PDF checks and text extraction (pypdf: BSD licence, pure Python, no system libs)."""

import io
import logging

from pypdf import PdfReader
from pypdf.errors import PyPdfError

from app.core.errors import UnsupportedFileError
from app.core.limits import MAX_PDF_PAGES

logger = logging.getLogger(__name__)

PDF_SIGNATURE = b"%PDF-"
_SIGNATURE_WINDOW = 1024  # the PDF spec lets the header sit anywhere in the first 1 KB


def looks_like_pdf(data: bytes) -> bool:
    """True if the bytes carry the PDF signature. The file name and the client's
    Content-Type are never trusted: a renamed .exe has the wrong bytes."""
    return PDF_SIGNATURE in data[:_SIGNATURE_WINDOW]


def extract_text(data: bytes) -> str:
    """All page text, pages joined by blank lines.

    Raises UnsupportedFileError when the PDF is unreadable, encrypted, longer than
    MAX_PDF_PAGES, or has no text layer (a scanned image: OCR is out of scope).
    """
    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted and not reader.decrypt(""):
            raise UnsupportedFileError("PDF is password-protected")
        if len(reader.pages) > MAX_PDF_PAGES:
            raise UnsupportedFileError(f"PDF has more than {MAX_PDF_PAGES} pages")
        pages = [page.extract_text() or "" for page in reader.pages]
    except (PyPdfError, ValueError, KeyError, OSError) as exc:
        # pypdf raises a mix of its own and builtin errors for malformed files.
        raise UnsupportedFileError("PDF could not be read") from exc
    text = "\n\n".join(p.strip() for p in pages).strip()
    if not text:
        raise UnsupportedFileError("PDF has no text layer (scanned image?)")
    return text
