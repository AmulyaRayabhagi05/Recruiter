"""Uploads: send PDFs, get a job back, poll the job until the resume is stored."""

from typing import Annotated

from fastapi import APIRouter, Depends, Form, Path, Response, UploadFile, status

from app.api.dependencies import get_ingest_service, require_api_key
from app.core.limits import MAX_EXTERNAL_ID_LEN, MAX_UPLOAD_BYTES
from app.models.ingest_job import BulkUploadAccepted, IngestJob, UploadAccepted
from app.models.problem import problem_responses
from app.services.ingest_service import IngestService, Upload

router = APIRouter(tags=["ingest"])

Service = Annotated[IngestService, Depends(get_ingest_service)]
WRITE_GUARD = [Depends(require_api_key)]


async def _read(file: UploadFile) -> Upload:
    # Read one byte past the cap: enough for the service to reject an oversize file
    # without ever holding more than the cap in memory.
    return Upload(filename=file.filename or "", data=await file.read(MAX_UPLOAD_BYTES + 1))


@router.post(
    "/resumes",
    response_model=UploadAccepted,
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=WRITE_GUARD,
    responses={200: {"description": "Same file already uploaded; the earlier job"}}
    | problem_responses(401, 409, 413, 415, 422),
)
async def upload_resume(
    service: Service,
    response: Response,
    file: UploadFile,
    external_id: Annotated[str | None, Form(min_length=1, max_length=MAX_EXTERNAL_ID_LEN)] = None,
) -> UploadAccepted:
    accepted = await service.accept(await _read(file), external_id)
    if accepted.duplicate:
        response.status_code = status.HTTP_200_OK  # nothing new was queued
    return accepted


@router.post(
    "/resumes/bulk",
    response_model=BulkUploadAccepted,
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=WRITE_GUARD,
    responses=problem_responses(401, 413, 415, 422),
)
async def upload_resumes_bulk(service: Service, files: list[UploadFile]) -> BulkUploadAccepted:
    return await service.accept_bulk([await _read(f) for f in files])


@router.get(
    "/ingest-jobs/{job_id}", response_model=IngestJob, responses=problem_responses(404, 422)
)
async def get_ingest_job(
    service: Service, job_id: Annotated[str, Path(pattern="^[0-9a-f]{24}$")]
) -> IngestJob:
    return await service.get_job(job_id)
