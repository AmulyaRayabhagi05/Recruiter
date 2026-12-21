"""What the services need from job-posting storage. Mongo implements it; tests fake it."""

from typing import Protocol

from app.interfaces.resume_repository import PageKey
from app.models.posting import NewPosting, Posting, PostingSummary, ShortlistEntry


class PostingRepository(Protocol):
    async def create(self, posting: NewPosting) -> Posting: ...

    async def get(self, posting_id: str) -> Posting | None:
        """`posting_id` is a 24-char hex string (validated by the router)."""
        ...

    async def list_page(self, limit: int, after: PageKey | None) -> list[PostingSummary]:
        """Most recently changed first; at most `limit` after `after`."""
        ...

    async def update(self, posting_id: str, fields: dict[str, object]) -> Posting | None:
        """Set top-level fields (title, requirements). None if there is no such posting."""
        ...

    async def delete(self, posting_id: str) -> bool: ...

    async def put_shortlisted(self, posting_id: str, entry: ShortlistEntry, cap: int) -> bool:
        """Add the entry, or change the note of the one already there. False when the
        posting is missing or its shortlist already holds `cap` people."""
        ...

    async def remove_shortlisted(self, posting_id: str, resume_id: str) -> bool:
        """False when the posting is missing."""
        ...
