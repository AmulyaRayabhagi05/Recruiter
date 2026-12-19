"""FastAPI app factory. Run with:  uvicorn app.main:app"""

import logging

from fastapi import FastAPI

from app.api.v1 import health_router
from app.core.config import get_settings
from app.core.errors import register_error_handlers
from app.core.logging import configure_logging
from app.core.middleware import register_request_middleware

API_V1_PREFIX = "/api/v1"


def create_app() -> FastAPI:
    """Build the app. A factory (not a module-level singleton) so tests get a fresh app."""
    settings = get_settings()
    configure_logging(settings.log_level)

    app = FastAPI(title="Recruiter: Resume Search", version=settings.app_version)
    register_request_middleware(app)
    register_error_handlers(app)
    app.include_router(health_router.router, prefix=API_V1_PREFIX)

    logging.getLogger(__name__).info(
        "app.started", extra={"env": settings.app_env.value, "version": settings.app_version}
    )
    return app


app = create_app()
