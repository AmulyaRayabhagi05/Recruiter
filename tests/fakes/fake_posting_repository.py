"""In-memory PostingRepository for unit tests: same rules as the Mongo one."""

import itertools
from datetime import UTC, datetime, timedelta

from app.interfaces.resume_repository import PageKey
from app.models.posting import NewPosting, Posting, PostingSummary, ShortlistEntry

_TS = datetime(2026, 1, 1, tzinfo=UTC)


class FakePostingRepository:
    def __init__(self) -> None:
        self.items: dict[str, Posting] = {}
        self._ids = itertools.count(1)
        self._ticks = itertools.count(1)

    def _now(self) -> datetime:
        return _TS + timedelta(seconds=next(self._ticks))  # every change is later

    async def create(self, posting: NewPosting) -> Posting:
        pid, now = f"{next(self._ids):024x}", self._now()
        self.items[pid] = Posting(id=pid, created_at=now, updated_at=now, **posting.model_dump())
        return self.items[pid]

    async def get(self, posting_id: str) -> Posting | None:
        return self.items.get(posting_id)

    async def list_page(self, limit: int, after: PageKey | None) -> list[PostingSummary]:
        ordered = sorted(self.items.values(), key=lambda p: (p.updated_at, p.id), reverse=True)
        if after:
            ordered = [p for p in ordered if (p.updated_at, p.id) < after]
        return [
            PostingSummary(
                id=p.id, title=p.title, shortlisted=len(p.shortlist), updated_at=p.updated_at
            )
            for p in ordered[:limit]
        ]

    async def update(self, posting_id: str, fields: dict[str, object]) -> Posting | None:
        if posting_id not in self.items:
            return None
        current = self.items[posting_id].model_dump()
        self.items[posting_id] = Posting.model_validate(
            current | fields | {"updated_at": self._now()}
        )
        return self.items[posting_id]

    async def delete(self, posting_id: str) -> bool:
        return self.items.pop(posting_id, None) is not None

    async def put_shortlisted(self, posting_id: str, entry: ShortlistEntry, cap: int) -> bool:
        posting = self.items.get(posting_id)
        if posting is None:
            return False
        listed = {e.resume_id: e for e in posting.shortlist}
        if entry.resume_id in listed:
            listed[entry.resume_id].note = entry.note
        elif len(posting.shortlist) >= cap:
            return False
        else:
            posting.shortlist.append(entry)
        posting.updated_at = self._now()
        return True

    async def remove_shortlisted(self, posting_id: str, resume_id: str) -> bool:
        posting = self.items.get(posting_id)
        if posting is None:
            return False
        posting.shortlist = [e for e in posting.shortlist if e.resume_id != resume_id]
        return True
