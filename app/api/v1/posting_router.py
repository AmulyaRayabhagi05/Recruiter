"""Job matching: read a pasted job description, rank resumes against its requirements,
save jobs and keep a shortlist per job, with a note on each person.

URLs say "jobs" (what recruiters call them); the code says "posting" because "job"
already means an upload job (/ingest/jobs).

No API key on these writes (vs ingest and the KB): the recruiter UI saves jobs and
shortlists from the browser, which can't hold a shared secret. A posting holds only what
recruiters typed, and it changes no resume. Accounts would close this (decision 010).
"""

from typing import Annotated

from fastapi import APIRouter, Body, Depends, Path, Query, status

from app.api.dependencies import get_posting_service, get_search_service
from app.core.limits import DEFAULT_PAGE_SIZE, MAX_CURSOR_LEN, MAX_PAGE_SIZE
from app.models.posting import (
    MatchRequest,
    NewPosting,
    Posting,
    PostingPage,
    PostingUpdate,
    ReadRequest,
    ReadResult,
    ShortlistNote,
)
from app.models.problem import problem_responses
from app.models.search import SearchPage
from app.services.posting_service import PostingService
from app.services.search_service import SearchService

router = APIRouter(prefix="/jobs", tags=["jobs"])

Service = Annotated[PostingService, Depends(get_posting_service)]
Search = Annotated[SearchService, Depends(get_search_service)]
Id = Annotated[str, Path(pattern="^[0-9a-f]{24}$")]


@router.post("/read", response_model=ReadResult, responses=problem_responses(422))
async def read_description(service: Service, request: ReadRequest) -> ReadResult:
    """Requirements read from a job description, for the recruiter to check and edit.
    `read_by` says whether the LLM or the rules read it."""
    return await service.read(request.text)


@router.post("/match", response_model=SearchPage, responses=problem_responses(422, 502))
async def match_requirements(search: Search, request: MatchRequest) -> SearchPage:
    """Resumes ranked by match % against the requirements. Required skills score fully
    and are listed as missing when absent; nice-to-haves add a smaller bonus and are
    never missing. Places and certifications filter; years and the title only score."""
    return await search.job(request)


@router.post(
    "",
    response_model=Posting,
    status_code=status.HTTP_201_CREATED,
    responses=problem_responses(422),
)
async def create_job(service: Service, posting: NewPosting) -> Posting:
    return await service.create(posting)


@router.get("", response_model=PostingPage, responses=problem_responses(422))
async def list_jobs(
    service: Service,
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE_SIZE)] = DEFAULT_PAGE_SIZE,
    cursor: Annotated[str | None, Query(max_length=MAX_CURSOR_LEN)] = None,
) -> PostingPage:
    return await service.list_page(limit, cursor)


@router.get("/{job_id}", response_model=Posting, responses=problem_responses(404, 422))
async def get_job(service: Service, job_id: Id) -> Posting:
    return await service.get(job_id)


@router.patch("/{job_id}", response_model=Posting, responses=problem_responses(404, 422))
async def update_job(service: Service, job_id: Id, change: PostingUpdate) -> Posting:
    return await service.update(job_id, change)


@router.delete(
    "/{job_id}", status_code=status.HTTP_204_NO_CONTENT, responses=problem_responses(404, 422)
)
async def delete_job(service: Service, job_id: Id) -> None:
    await service.delete(job_id)


@router.put(
    "/{job_id}/shortlist/{resume_id}",
    response_model=Posting,
    responses=problem_responses(404, 409, 422),
)
async def shortlist_resume(
    service: Service,
    job_id: Id,
    resume_id: Id,
    body: Annotated[ShortlistNote, Body()] = ShortlistNote(),
) -> Posting:
    """Add the person to this job's shortlist, or change the note on them (idempotent)."""
    return await service.shortlist(job_id, resume_id, body.note)


@router.delete(
    "/{job_id}/shortlist/{resume_id}",
    response_model=Posting,
    responses=problem_responses(404, 422),
)
async def unshortlist_resume(service: Service, job_id: Id, resume_id: Id) -> Posting:
    return await service.unshortlist(job_id, resume_id)
