"""What the services need from resume storage. Mongo implements it; unit tests fake it."""

from datetime import datetime
from typing import Protocol

from app.models.resume import NewResume, Resume, ResumeTags

# Keyset position: (updated_at, id) of the last item already returned.
PageKey = tuple[datetime, str]


class ResumeRepository(Protocol):
    async def get_by_id(self, resume_id: str) -> Resume | None:
        """`resume_id` is a 24-char hex string (validated by the router)."""
        ...

    async def get_by_external_id(self, external_id: str) -> Resume | None: ...

    async def list_page(self, limit: int, after: PageKey | None) -> list[Resume]:
        """Newest `updated_at` first. Returns at most `limit` items after `after`."""
        ...

    async def insert_many(
        self,
        resumes: list[NewResume],
        embeddings: list[list[float]] | None = None,
        embedded_with: str | None = None,
    ) -> list[str]:
        """Store resumes (and their vectors and the model that made them, if given),
        returning new ids in order.

        Raises ConflictError if an external_id is already taken."""
        ...

    async def list_tags(
        self, skill_ids: list[str] | None = None, unmapped: list[str] | None = None
    ) -> list[ResumeTags]:
        """KB fields of resumes having any of `skill_ids` or `unmapped` terms.
        Both None means every resume (a full re-tag after an import)."""
        ...

    async def set_tags(self, tags: list[ResumeTags]) -> None: ...

    async def stale_embeddings(self, model: str, after: str | None, limit: int) -> list[Resume]:
        """Up to `limit` resumes whose vector is missing or made by another model, in id
        order after the id `after`."""
        ...

    async def set_embeddings(self, vectors: dict[str, list[float]], model: str) -> None:
        """Store each resume's new vector (by id) and the model that made it."""
        ...

    async def get_embedding(self, resume_id: str) -> list[float] | None:
        """The stored vector, or None if the resume has none (or doesn't exist)."""
        ...
