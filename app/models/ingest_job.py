"""Upload jobs: one per uploaded PDF, processed in the background."""

from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, Field


class JobStatus(StrEnum):
    QUEUED = "queued"
    PROCESSING = "processing"
    DONE = "done"
    FAILED = "failed"


class NewIngestJob(BaseModel):
    filename: str
    size_bytes: int
    sha256: str
    external_id: str | None = None


class IngestJob(NewIngestJob):
    id: str
    status: JobStatus
    attempts: int = 0
    resume_id: str | None = Field(None, description="Set when status is done")
    error_code: str | None = Field(None, description="Stable code when status is failed")
    error_detail: str | None = None
    created_at: datetime
    updated_at: datetime


class UploadAccepted(BaseModel):
    job: IngestJob
    duplicate: bool = Field(
        description="True if this exact file was already uploaded; `job` is the earlier one"
    )


class BulkUploadAccepted(BaseModel):
    items: list[UploadAccepted]
