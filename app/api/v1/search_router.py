"""Resume search: keyword, NLP and similar resumes, with filters, facets, highlights and
a match % on every result.

POST (vs GET with query parameters): filters are lists and ranges, and a JSON body keeps
them typed, validated and documented. Search changes nothing; it only reads.
"""

from typing import Annotated

from fastapi import APIRouter, Body, Depends, Path, Query

from app.api.dependencies import get_search_service, get_suggest_service
from app.core.limits import MAX_QUERY_LEN
from app.models.problem import problem_responses
from app.models.search import SearchPage, SearchRequest, SimilarRequest, Suggestion
from app.services.search_service import SearchService
from app.services.suggest_service import SuggestService

router = APIRouter(prefix="/search", tags=["search"])
similar_router = APIRouter(prefix="/resumes", tags=["search"])

Service = Annotated[SearchService, Depends(get_search_service)]
Suggest = Annotated[SuggestService, Depends(get_suggest_service)]


@router.get("/suggest", response_model=list[Suggestion], responses=problem_responses(422, 502))
async def suggest(
    service: Suggest, q: Annotated[str, Query(max_length=MAX_QUERY_LEN)] = ""
) -> list[Suggestion]:
    """Completions for the search box as it is typed: skills, current job titles and
    locations found in the resumes, commonest first. A GET, so browsers may cache it."""
    return await service.suggest(q)


@router.post("/keyword", response_model=SearchPage, responses=problem_responses(422, 502))
async def keyword_search(service: Service, request: SearchRequest) -> SearchPage:
    return await service.keyword(request)


@router.post("/nlp", response_model=SearchPage, responses=problem_responses(422, 502))
async def nlp_search(service: Service, request: SearchRequest) -> SearchPage:
    """Plain-language search: "senior python engineer in Austin, 5+ years, AWS certified".
    Years, places and certifications become filters; seniority words and meaning score.
    `understood` shows how the query was read."""
    return await service.nlp(request)


@similar_router.post(
    "/{resume_id}/similar", response_model=SearchPage, responses=problem_responses(404, 422, 502)
)
async def similar_resumes(
    service: Service,
    resume_id: Annotated[str, Path(pattern="^[0-9a-f]{24}$")],
    request: Annotated[SimilarRequest, Body()] = SimilarRequest(),
) -> SearchPage:
    """Resumes like this one (5 by default): skills used at work, years, current title
    and meaning. Optional filters narrow them; the resume itself is never listed."""
    return await service.similar(resume_id, request)
