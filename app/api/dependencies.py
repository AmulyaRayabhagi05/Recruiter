"""FastAPI dependency providers: the one place routers get their services from.

Unit tests swap these with `app.dependency_overrides` to inject fakes.
"""

from collections.abc import Awaitable, Callable

from fastapi import Depends, Request
from pymongo.asynchronous.database import AsyncDatabase

from app.interfaces.resume_repository import ResumeRepository
from app.repositories.mongo import Document, ping
from app.repositories.resume_repository import MongoResumeRepository
from app.services.resume_service import ResumeService


def get_database(request: Request) -> AsyncDatabase[Document]:
    db: AsyncDatabase[Document] = request.app.state.db  # set by the lifespan in app.main
    return db


def get_db_ping(
    db: AsyncDatabase[Document] = Depends(get_database),
) -> Callable[[], Awaitable[None]]:
    return lambda: ping(db)


def get_resume_repository(
    db: AsyncDatabase[Document] = Depends(get_database),
) -> ResumeRepository:
    return MongoResumeRepository(db)


def get_resume_service(
    repo: ResumeRepository = Depends(get_resume_repository),
) -> ResumeService:
    return ResumeService(repo)
