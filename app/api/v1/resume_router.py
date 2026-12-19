"""ID search: fetch one resume by id or external id, or page through all of them."""

from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query

from app.api.dependencies import get_resume_service
from app.core.limits import DEFAULT_PAGE_SIZE, MAX_EXTERNAL_ID_LEN, MAX_PAGE_SIZE
from app.models.problem import problem_responses
from app.models.resume import Resume, ResumePage
from app.services.resume_service import ResumeService

router = APIRouter(prefix="/resumes", tags=["resumes"])

Service = Annotated[ResumeService, Depends(get_resume_service)]


@router.get("", response_model=ResumePage, responses=problem_responses(422))
async def list_resumes(
    service: Service,
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE_SIZE)] = DEFAULT_PAGE_SIZE,
    cursor: Annotated[str | None, Query(max_length=200)] = None,
) -> ResumePage:
    return await service.list_page(limit, cursor)


# Declared before /{resume_id} only for readability: the paths can't collide, since
# this one has two segments.
@router.get(
    "/by-external-id/{external_id}",
    response_model=Resume,
    responses=problem_responses(404, 422),
)
async def get_resume_by_external_id(
    service: Service,
    external_id: Annotated[str, Path(min_length=1, max_length=MAX_EXTERNAL_ID_LEN)],
) -> Resume:
    return await service.get_by_external_id(external_id)


@router.get("/{resume_id}", response_model=Resume, responses=problem_responses(404, 422))
async def get_resume(
    service: Service,
    # Format checked here (422) rather than letting a bad id reach Mongo: the
    # caller learns the id is malformed, not merely missing.
    resume_id: Annotated[str, Path(pattern="^[0-9a-f]{24}$")],
) -> Resume:
    return await service.get(resume_id)
