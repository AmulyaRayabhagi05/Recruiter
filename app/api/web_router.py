"""The recruiter UI (web/, built by Vite) served by the API itself.

Same app and origin (vs a separate static host): one free Space to deploy, no CORS, and the
UI and API can never be out of step. The UI routes in the browser (/resumes/<id>), so any
path that isn't a built file gets index.html; unknown /api paths still 404 as problem+json.
"""

from pathlib import Path

from fastapi import APIRouter
from fastapi.responses import FileResponse

from app.core.errors import NotFoundError


def build_web_router(root: Path) -> APIRouter:
    """Routes serving the built UI in `root` (must hold index.html). Include it last: its
    catch-all path would otherwise shadow API routes."""
    root = root.resolve()
    router = APIRouter(include_in_schema=False)

    @router.get("/{path:path}")
    async def web(path: str) -> FileResponse:
        if path == "api" or path.startswith("api/"):
            raise NotFoundError(f"No API route at /{path}")
        file = (root / path).resolve()
        # is_relative_to: "../" in the path must never reach files outside the build.
        if path and file.is_file() and file.is_relative_to(root):
            return FileResponse(file)
        return FileResponse(root / "index.html")

    return router
