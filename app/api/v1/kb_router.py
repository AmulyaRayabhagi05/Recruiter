"""Knowledge base: look skills up, and review the new terms found in resumes."""

from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query

from app.api.dependencies import get_kb_service, require_api_key
from app.core.limits import DEFAULT_PAGE_SIZE, MAX_PAGE_SIZE, MAX_TERM_LEN
from app.models.problem import problem_responses
from app.models.skill import AcceptCandidate, CandidateStatus, KbCandidate, Skill
from app.services.kb_service import KbService

router = APIRouter(prefix="/kb", tags=["knowledge base"])

Service = Annotated[KbService, Depends(get_kb_service)]
Term = Annotated[str, Path(min_length=1, max_length=MAX_TERM_LEN)]
WRITE_GUARD = [Depends(require_api_key)]


@router.get("/resolve", response_model=Skill, responses=problem_responses(404, 422))
async def resolve_term(
    service: Service, term: Annotated[str, Query(min_length=1, max_length=MAX_TERM_LEN)]
) -> Skill:
    """Which skill a term means: "k8s" -> kubernetes, with its parents and categories."""
    return await service.resolve(term)


@router.get("/skills/{skill_id}", response_model=Skill, responses=problem_responses(404, 422))
async def get_skill(
    service: Service, skill_id: Annotated[str, Path(pattern="^[a-z0-9-]{1,120}$")]
) -> Skill:
    return await service.get_skill(skill_id)


@router.get("/candidates", response_model=list[KbCandidate], responses=problem_responses(422))
async def list_candidates(
    service: Service,
    status: CandidateStatus = CandidateStatus.PENDING,
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE_SIZE)] = DEFAULT_PAGE_SIZE,
) -> list[KbCandidate]:
    """New terms seen in resumes, most-seen first. `pending` ones have an LLM proposal."""
    return await service.list_candidates(status, limit)


@router.post(
    "/candidates/{term}/accept",
    response_model=Skill,
    dependencies=WRITE_GUARD,
    responses=problem_responses(401, 404, 409, 422),
)
async def accept_candidate(
    service: Service, term: Term, decision: AcceptCandidate | None = None
) -> Skill:
    """Add the term to the KB (fields left out come from the proposal) and re-tag the
    resumes that mention it."""
    return await service.accept(term, decision or AcceptCandidate())


@router.post(
    "/candidates/{term}/reject",
    response_model=KbCandidate,
    dependencies=WRITE_GUARD,
    responses=problem_responses(401, 404, 409),
)
async def reject_candidate(service: Service, term: Term) -> KbCandidate:
    return await service.reject(term)
