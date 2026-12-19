"""Accepting uploads: validate the file, store it, queue a job. The heavy work
(text extraction, LLM, embedding) happens later in the worker, so an upload
returns in milliseconds and a slow or rate-limited LLM never blocks a request."""

import hashlib
import logging
from dataclasses import dataclass
from pathlib import PurePath

from app.core.errors import (
    ConflictError,
    InputValidationError,
    NotFoundError,
    PayloadTooLargeError,
    UnsupportedFileError,
)
from app.core.limits import MAX_BULK_FILES, MAX_FILENAME_LEN, MAX_UPLOAD_BYTES
from app.interfaces.file_store import FileStore
from app.interfaces.ingest_job_repository import IngestJobRepository
from app.interfaces.resume_repository import ResumeRepository
from app.models.ingest_job import BulkUploadAccepted, IngestJob, NewIngestJob, UploadAccepted
from app.services.pdf_text import looks_like_pdf

logger = logging.getLogger(__name__)

PDF_CONTENT_TYPE = "application/pdf"
DEFAULT_FILENAME = "resume.pdf"


@dataclass(frozen=True)
class Upload:
    filename: str
    data: bytes


def pdf_key(sha256: str) -> str:
    """Storage key of an uploaded PDF. Keyed by content hash (vs resume id): the same
    file uploaded twice is stored once, and the key is known before the resume exists."""
    return f"resumes/{sha256}.pdf"


def clean_filename(name: str | None) -> str:
    """Last path component only (a client may send "C:\\x\\cv.pdf"), capped in length.
    The name is only shown back to people; it is never used as a storage path."""
    base = PurePath((name or "").replace("\\", "/")).name.strip()
    return base[:MAX_FILENAME_LEN] or DEFAULT_FILENAME


def validate_upload(upload: Upload) -> None:
    """Raises PayloadTooLargeError (413) or UnsupportedFileError (415)."""
    if len(upload.data) > MAX_UPLOAD_BYTES:
        raise PayloadTooLargeError(f"File is larger than {MAX_UPLOAD_BYTES // (1024 * 1024)} MB")
    if not looks_like_pdf(upload.data):
        raise UnsupportedFileError("Only PDF files are accepted")


class IngestService:
    def __init__(
        self, jobs: IngestJobRepository, resumes: ResumeRepository, files: FileStore
    ) -> None:
        self._jobs = jobs
        self._resumes = resumes
        self._files = files

    async def accept(self, upload: Upload, external_id: str | None = None) -> UploadAccepted:
        """Queue one PDF. The same file again returns the earlier job (duplicate=True).

        Raises PayloadTooLargeError, UnsupportedFileError, ConflictError (external id
        already used by a stored resume), UpstreamError (file storage failed).
        """
        validate_upload(upload)
        return await self._queue(upload, external_id)

    async def accept_bulk(self, uploads: list[Upload]) -> BulkUploadAccepted:
        """Queue up to MAX_BULK_FILES PDFs. Every file is validated before any is
        queued, so a bad file rejects the whole request instead of half of it."""
        if not 1 <= len(uploads) <= MAX_BULK_FILES:
            raise InputValidationError(f"Send between 1 and {MAX_BULK_FILES} files")
        for upload in uploads:
            validate_upload(upload)
        items = [await self._queue(u, None) for u in uploads]
        logger.info("ingest.bulk_accepted", extra={"count": len(items)})
        return BulkUploadAccepted(items=items)

    async def get_job(self, job_id: str) -> IngestJob:
        job = await self._jobs.get(job_id)
        if job is None:
            raise NotFoundError(f"No ingest job with id {job_id}")
        return job

    async def _queue(self, upload: Upload, external_id: str | None) -> UploadAccepted:
        sha256 = hashlib.sha256(upload.data).hexdigest()
        existing = await self._jobs.find_active_by_sha(sha256)
        if existing:
            logger.info("ingest.duplicate", extra={"job_id": existing.id})
            return UploadAccepted(job=existing, duplicate=True)
        if external_id and await self._resumes.get_by_external_id(external_id):
            raise ConflictError("A resume with that external id already exists")
        await self._files.put(pdf_key(sha256), upload.data, PDF_CONTENT_TYPE)
        job = await self._jobs.create(
            NewIngestJob(
                filename=clean_filename(upload.filename),
                size_bytes=len(upload.data),
                sha256=sha256,
                external_id=external_id,
            )
        )
        logger.info("ingest.queued", extra={"job_id": job.id, "size_bytes": job.size_bytes})
        return UploadAccepted(job=job, duplicate=False)
