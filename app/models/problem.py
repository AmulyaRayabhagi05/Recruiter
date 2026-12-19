"""The error body every endpoint returns (see app/core/errors.py). Used for API docs."""

from pydantic import BaseModel


class Problem(BaseModel):
    type: str = "about:blank"
    title: str
    status: int
    code: str
    detail: str
    request_id: str


def problem_responses(*statuses: int) -> dict[int | str, dict[str, object]]:
    """OpenAPI `responses=` entry documenting the problem+json body for these statuses."""
    return {s: {"model": Problem, "content": {"application/problem+json": {}}} for s in statuses}
