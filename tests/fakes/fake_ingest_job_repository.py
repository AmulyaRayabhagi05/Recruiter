"""In-memory IngestJobRepository for unit tests: same state rules as the Mongo one."""

import itertools
from datetime import UTC, datetime

from app.models.ingest_job import IngestJob, JobStatus, NewIngestJob

_TS = datetime(2026, 1, 1, tzinfo=UTC)


class FakeIngestJobRepository:
    def __init__(self) -> None:
        self.jobs: dict[str, IngestJob] = {}
        self._ids = itertools.count(1)

    async def create(self, job: NewIngestJob) -> IngestJob:
        jid = f"{next(self._ids):024x}"
        self.jobs[jid] = IngestJob(
            id=jid, status=JobStatus.QUEUED, created_at=_TS, updated_at=_TS, **job.model_dump()
        )
        return self.jobs[jid]

    async def get(self, job_id: str) -> IngestJob | None:
        return self.jobs.get(job_id)

    async def find_active_by_sha(self, sha256: str) -> IngestJob | None:
        return next(
            (j for j in self.jobs.values() if j.sha256 == sha256 and j.status != JobStatus.FAILED),
            None,
        )

    async def claim_next(self) -> IngestJob | None:
        # No clock here: a retried job is claimable at once, which is what tests want.
        job = next((j for j in self.jobs.values() if j.status == JobStatus.QUEUED), None)
        if job is None:
            return None
        return self._update(job.id, status=JobStatus.PROCESSING, attempts=job.attempts + 1)

    async def count_open(self) -> int:
        return sum(j.status in (JobStatus.QUEUED, JobStatus.PROCESSING) for j in self.jobs.values())

    async def mark_done(self, job_id: str, resume_id: str) -> None:
        self._update(job_id, status=JobStatus.DONE, resume_id=resume_id)

    async def mark_failed(self, job_id: str, code: str, detail: str) -> None:
        self._update(job_id, status=JobStatus.FAILED, error_code=code, error_detail=detail)

    async def retry_later(self, job_id: str, code: str, detail: str) -> None:
        self._update(job_id, status=JobStatus.QUEUED, error_code=code, error_detail=detail)

    def _update(self, job_id: str, **fields: object) -> IngestJob:
        self.jobs[job_id] = self.jobs[job_id].model_copy(update=fields)
        return self.jobs[job_id]
