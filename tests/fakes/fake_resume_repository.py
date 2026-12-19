"""In-memory ResumeRepository for unit tests: same ordering and paging rules as Mongo."""

import itertools
from datetime import UTC, datetime, timedelta

from app.core.errors import ConflictError
from app.interfaces.resume_repository import PageKey
from app.models.resume import NewResume, Resume

_BASE_TIME = datetime(2026, 1, 1, tzinfo=UTC)


class FakeResumeRepository:
    def __init__(self) -> None:
        self.items: dict[str, Resume] = {}
        self.embeddings: dict[str, list[float]] = {}
        self._ids = itertools.count(1)

    async def get_by_id(self, resume_id: str) -> Resume | None:
        return self.items.get(resume_id)

    async def get_by_external_id(self, external_id: str) -> Resume | None:
        return next((r for r in self.items.values() if r.external_id == external_id), None)

    async def list_page(self, limit: int, after: PageKey | None) -> list[Resume]:
        ordered = sorted(self.items.values(), key=lambda r: (r.updated_at, r.id), reverse=True)
        if after:
            ordered = [r for r in ordered if (r.updated_at, r.id) < after]
        return ordered[:limit]

    async def insert_many(
        self, resumes: list[NewResume], embeddings: list[list[float]] | None = None
    ) -> list[str]:
        ids = []
        for r in resumes:
            if r.external_id and await self.get_by_external_id(r.external_id):
                raise ConflictError("A resume with that external id already exists")
            n = next(self._ids)
            rid = f"{n:024x}"
            # Each insert one minute apart so ordering is deterministic in tests.
            ts = _BASE_TIME + timedelta(minutes=n)
            self.items[rid] = Resume(id=rid, created_at=ts, updated_at=ts, **r.model_dump())
            if embeddings:
                self.embeddings[rid] = embeddings[len(ids)]
            ids.append(rid)
        return ids


def new_resume(name: str = "Ada Lovelace", **fields: object) -> NewResume:
    return NewResume.model_validate({"name": name, **fields})
