"""Health endpoint: tells the host the process is up and which build is running."""

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from app.core.config import Settings, get_settings

router = APIRouter(tags=["health"])


class HealthResponse(BaseModel):
    status: str
    app: str
    version: str
    env: str


@router.get("/health", response_model=HealthResponse)
def health(settings: Settings = Depends(get_settings)) -> HealthResponse:
    # Liveness only. A DB readiness check arrives with the repositories (Phase 3),
    # so a sleeping/slow Atlas can't make the host restart a healthy container.
    return HealthResponse(
        status="ok",
        app=settings.app_name,
        version=settings.app_version,
        env=settings.app_env.value,
    )
