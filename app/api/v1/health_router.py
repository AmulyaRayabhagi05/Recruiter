"""Health endpoints: liveness (process up) and readiness (database reachable)."""

from collections.abc import Awaitable, Callable

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from app.api.dependencies import get_db_ping
from app.core.config import Settings, get_settings
from app.models.problem import problem_responses

router = APIRouter(tags=["health"])


class HealthResponse(BaseModel):
    status: str
    app: str
    version: str
    env: str


class ReadyResponse(BaseModel):
    status: str


@router.get("/health", response_model=HealthResponse)
def health(settings: Settings = Depends(get_settings)) -> HealthResponse:
    # Liveness only, kept separate from /health/ready: the container HEALTHCHECK uses
    # this one, so a sleeping/slow Atlas can't make the host restart a healthy process.
    return HealthResponse(
        status="ok",
        app=settings.app_name,
        version=settings.app_version,
        env=settings.app_env.value,
    )


@router.get("/health/ready", response_model=ReadyResponse, responses=problem_responses(502))
async def ready(
    db_ping: Callable[[], Awaitable[None]] = Depends(get_db_ping),
) -> ReadyResponse:
    """200 when MongoDB answers a ping; 502 `upstream_error` otherwise."""
    await db_ping()
    return ReadyResponse(status="ready")
