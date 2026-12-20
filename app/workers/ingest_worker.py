"""Background worker: turns queued uploads into stored, searchable resumes.

Runs as an asyncio task inside the API container (vs a separate worker service):
free hosting gives one container, and the queue lives in Mongo, so a second worker
could be started later with no code change (claiming is atomic).

Per job: PDF -> text -> contact (rules) -> redact -> sections -> fields (extractor) -> KB tags
-> embedding -> one insert. Failures are sorted into "retry later" (an outside
service hiccup) and "failed for good" (a bad file), each with a stable error code.
"""

import asyncio
import contextlib
import logging
import time

from app.core.errors import AppError, UpstreamError
from app.core.limits import JOB_MAX_ATTEMPTS, MAX_LLM_INPUT_CHARS, WORKER_IDLE_POLL_SECONDS
from app.interfaces.embedder import Embedder
from app.interfaces.extractor import Extractor
from app.interfaces.file_store import FileStore
from app.interfaces.ingest_job_repository import IngestJobRepository
from app.interfaces.resume_repository import ResumeRepository
from app.models.ingest_job import IngestJob
from app.models.resume import NewResume, ResumeFile
from app.services.ingest_service import pdf_key
from app.services.kb_service import KbService
from app.services.pdf_text import extract_text
from app.services.resume_parser import find_contact, redact_contact, split_sections
from app.services.resume_text import embedding_text, vector_tag

logger = logging.getLogger(__name__)


class IngestWorker:
    def __init__(
        self,
        jobs: IngestJobRepository,
        resumes: ResumeRepository,
        files: FileStore,
        extractor: Extractor,
        embedder: Embedder,
        kb: KbService,
    ) -> None:
        self._jobs = jobs
        self._resumes = resumes
        self._files = files
        self._extractor = extractor
        self._embedder = embedder
        self._kb = kb

    async def run_forever(self, stop: asyncio.Event) -> None:
        """Process jobs until `stop` is set, sleeping briefly when the queue is empty."""
        logger.info("worker.started")
        while not stop.is_set():
            try:
                busy = await self.run_once()
            except Exception:
                # Broad on purpose: this loop must outlive any one failure (e.g. the DB
                # waking up on the free tier). The job itself is retried via its lock.
                logger.exception("worker.loop_error")
                busy = False
            if not busy:
                # Wait on the stop event (vs a plain sleep) so shutdown is immediate.
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(stop.wait(), WORKER_IDLE_POLL_SECONDS)
        logger.info("worker.stopped")

    async def run_once(self) -> bool:
        """Claim and process one job. Returns False when there was nothing to do."""
        job = await self._jobs.claim_next()
        if job is None:
            return False
        if job.attempts > JOB_MAX_ATTEMPTS:
            # Only reachable when a worker died mid-job repeatedly (lock expired).
            await self._jobs.mark_failed(job.id, "too_many_attempts", "Gave up after retries")
            logger.error("ingest.failed", extra={"job_id": job.id, "code": "too_many_attempts"})
            return True
        started = time.perf_counter()
        try:
            resume_id = await self._process(job)
        except UpstreamError as exc:
            await self._retry_or_fail(job, exc)
        except AppError as exc:
            await self._jobs.mark_failed(job.id, exc.code, exc.detail)
            logger.warning("ingest.failed", extra={"job_id": job.id, "code": exc.code})
        except Exception as exc:
            logger.exception("ingest.failed", extra={"job_id": job.id, "code": "internal_error"})
            await self._jobs.mark_failed(job.id, "internal_error", type(exc).__name__)
        else:
            await self._jobs.mark_done(job.id, resume_id)
            ms = round((time.perf_counter() - started) * 1000, 1)
            logger.info("ingest.done", extra={"job_id": job.id, "latency_ms": ms})
        return True

    async def _retry_or_fail(self, job: IngestJob, exc: UpstreamError) -> None:
        if job.attempts < JOB_MAX_ATTEMPTS:
            await self._jobs.retry_later(job.id, exc.code, exc.detail)
            logger.warning("ingest.retry", extra={"job_id": job.id, "attempts": job.attempts})
        else:
            await self._jobs.mark_failed(job.id, exc.code, exc.detail)
            logger.error("ingest.failed", extra={"job_id": job.id, "code": exc.code})

    async def _process(self, job: IngestJob) -> str:
        data = await self._files.get(pdf_key(job.sha256))
        resume = await self.build_resume(extract_text(data))
        resume.external_id = job.external_id
        resume.file = ResumeFile(
            filename=job.filename, size_bytes=job.size_bytes, sha256=job.sha256
        )
        [vector] = await self._embedder.embed([embedding_text(resume)])
        tag = vector_tag(self._embedder.name)
        [resume_id] = await self._resumes.insert_many([resume], [vector], tag)
        return resume_id

    async def build_resume(self, text: str) -> NewResume:
        """Structured resume from PDF text. Contact details are taken out with rules
        first, so the extractor (an outside LLM in production) never sees them."""
        contact = find_contact(text)
        redacted = redact_contact(text)[:MAX_LLM_INPUT_CHARS]
        sections = split_sections(redacted)
        resume = await self._extractor.extract(redacted, sections)
        resume.sections = sections  # before tagging: skill evidence is read from it
        resume = await self._kb.tag(resume)
        resume.contact = contact
        return resume
