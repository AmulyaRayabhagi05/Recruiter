"""ID lookup, paging and original-file download for stored resumes."""

import base64
import binascii
import logging
from datetime import datetime
from typing import Protocol

from app.core.errors import InputValidationError, NotFoundError
from app.core.limits import MAX_PAGE_SIZE
from app.interfaces.file_store import FileStore
from app.interfaces.resume_repository import PageKey, ResumeRepository
from app.models.resume import Resume, ResumeFile, ResumePage
from app.services.ingest_service import pdf_key

logger = logging.getLogger(__name__)

_HEX = frozenset("0123456789abcdef")


class ResumeService:
    def __init__(self, repo: ResumeRepository, files: FileStore) -> None:
        self._repo = repo
        self._files = files

    async def get(self, resume_id: str) -> Resume:
        """Raises NotFoundError if no resume has this id."""
        resume = await self._repo.get_by_id(resume_id)
        if resume is None:
            raise NotFoundError(f"No resume with id {resume_id}")
        return resume

    async def get_by_external_id(self, external_id: str) -> Resume:
        """Raises NotFoundError if no resume has this external id."""
        resume = await self._repo.get_by_external_id(external_id)
        if resume is None:
            raise NotFoundError("No resume with that external id")
        return resume

    async def get_file(self, resume_id: str) -> tuple[ResumeFile, bytes]:
        """The original PDF. Raises NotFoundError if the resume or its file is missing
        (resumes loaded by the seed script have no file)."""
        resume = await self.get(resume_id)
        if resume.file is None:
            raise NotFoundError("This resume has no uploaded file")
        return resume.file, await self._files.get(pdf_key(resume.file.sha256))

    async def list_page(self, limit: int, cursor: str | None) -> ResumePage:
        """One page, newest first. Raises InputValidationError on a bad limit or cursor."""
        if not 1 <= limit <= MAX_PAGE_SIZE:
            raise InputValidationError(f"limit must be between 1 and {MAX_PAGE_SIZE}")
        after = decode_cursor(cursor) if cursor else None
        # Ask for one extra row: if it comes back there is a next page, with no count query.
        rows = await self._repo.list_page(limit + 1, after)
        items, has_more = rows[:limit], len(rows) > limit
        next_cursor = encode_cursor(items[-1]) if has_more else None
        logger.info("resumes.page_listed", extra={"count": len(items), "has_more": has_more})
        return ResumePage(items=items, next_cursor=next_cursor)


class Keyed(Protocol):
    """Anything paged newest first by (updated_at, id): resumes and job postings."""

    @property
    def id(self) -> str: ...

    @property
    def updated_at(self) -> datetime: ...


def encode_cursor(last: Keyed) -> str:
    """Opaque to clients: base64 of "<updated_at iso>|<id>" of the last item returned."""
    raw = f"{last.updated_at.isoformat()}|{last.id}"
    return base64.urlsafe_b64encode(raw.encode()).decode()


def decode_cursor(cursor: str) -> PageKey:
    """Raises InputValidationError for anything that isn't a cursor we issued."""
    try:
        updated_iso, resume_id = base64.urlsafe_b64decode(cursor).decode().split("|")
        updated_at = datetime.fromisoformat(updated_iso)
    except (binascii.Error, UnicodeDecodeError, ValueError) as exc:
        raise InputValidationError("Invalid cursor") from exc
    if len(resume_id) != 24 or not set(resume_id) <= _HEX or updated_at.tzinfo is None:
        raise InputValidationError("Invalid cursor")
    return updated_at, resume_id
