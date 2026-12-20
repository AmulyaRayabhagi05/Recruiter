"""In-memory ResumeRepository for unit tests: same ordering and paging rules as Mongo."""

import itertools
from datetime import UTC, datetime, timedelta

from app.core.errors import ConflictError
from app.interfaces.resume_repository import PageKey
from app.models.resume import NewResume, Resume, ResumeTags, evidence_text

_BASE_TIME = datetime(2026, 1, 1, tzinfo=UTC)


class FakeResumeRepository:
    def __init__(self) -> None:
        self.items: dict[str, Resume] = {}
        self.embeddings: dict[str, list[float]] = {}
        self.embedded_with: dict[str, str | None] = {}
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
        self,
        resumes: list[NewResume],
        embeddings: list[list[float]] | None = None,
        embedded_with: str | None = None,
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
                self.embedded_with[rid] = embedded_with
            ids.append(rid)
        return ids

    async def list_tags(
        self, skill_ids: list[str] | None = None, unmapped: list[str] | None = None
    ) -> list[ResumeTags]:
        everything = skill_ids is None and unmapped is None
        return [
            ResumeTags(
                id=r.id,
                skills=r.skills,
                skill_ancestors=r.skill_ancestors,
                skill_categories=r.skill_categories,
                unmapped_skills=r.unmapped_skills,
                evidenced_skills=r.evidenced_skills,
                evidenced_ancestors=r.evidenced_ancestors,
                category_strength=r.category_strength,
                titles=r.titles,
                evidence=evidence_text((j.title for j in r.jobs), r.sections, r.projects),
                jobs=r.jobs,
            )
            for r in self.items.values()
            if everything
            or set(r.skills) & set(skill_ids or [])
            or set(r.unmapped_skills) & set(unmapped or [])
        ]

    async def set_tags(self, tags: list[ResumeTags]) -> None:
        for t in tags:
            # Validate like a stored round-trip would, so nested tags (titles) stay models.
            item = self.items[t.id]
            self.items[t.id] = type(item).model_validate(
                item.model_dump() | t.model_dump(exclude={"id"})
            )

    async def stale_embeddings(self, model: str, after: str | None, limit: int) -> list[Resume]:
        stale = [
            r
            for rid, r in sorted(self.items.items())
            if self.embedded_with.get(rid) != model and (after is None or rid > after)
        ]
        return stale[:limit]

    async def set_embeddings(self, vectors: dict[str, list[float]], model: str) -> None:
        for rid, vector in vectors.items():
            self.embeddings[rid] = vector
            self.embedded_with[rid] = model

    async def get_embedding(self, resume_id: str) -> list[float] | None:
        return self.embeddings.get(resume_id)


def new_resume(name: str = "Ada Lovelace", **fields: object) -> NewResume:
    return NewResume.model_validate({"name": name, **fields})
