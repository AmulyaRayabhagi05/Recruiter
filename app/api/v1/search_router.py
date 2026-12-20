"""Keyword search over resumes, with filters, facets, highlights and a match %.

POST (vs GET with query parameters): filters are lists and ranges, and a JSON body keeps
them typed, validated and documented. Search changes nothing; it only reads.
"""

from typing import Annotated

from fastapi import APIRouter, Depends

from app.api.dependencies import get_search_service
from app.models.problem import problem_responses
from app.models.search import SearchPage, SearchRequest
from app.services.search_service import SearchService

router = APIRouter(prefix="/search", tags=["search"])

Service = Annotated[SearchService, Depends(get_search_service)]


@router.post("/keyword", response_model=SearchPage, responses=problem_responses(422, 502))
async def keyword_search(service: Service, request: SearchRequest) -> SearchPage:
    return await service.keyword(request)
