"""The upload queue. Mongo implements it (a `jobs` collection, no Redis)."""

from typing import Protocol

from app.models.ingest_job import IngestJob, NewIngestJob


class IngestJobRepository(Protocol):
    async def create(self, job: NewIngestJob) -> IngestJob: ...

    async def get(self, job_id: str) -> IngestJob | None: ...

    async def find_active_by_sha(self, sha256: str) -> IngestJob | None:
        """A queued, processing or done job for this exact file, if any."""
        ...

    async def claim_next(self) -> IngestJob | None:
        """Atomically take the oldest available job (queued, or processing with an
        expired lock) and lock it. Increments `attempts`. None when nothing is ready."""
        ...

    async def count_open(self) -> int:
        """Jobs not finished yet (queued, waiting to retry, or processing)."""
        ...

    async def mark_done(self, job_id: str, resume_id: str) -> None: ...

    async def mark_failed(self, job_id: str, code: str, detail: str) -> None: ...

    async def retry_later(self, job_id: str, code: str, detail: str) -> None:
        """Back to queued, available again after the retry delay."""
        ...
