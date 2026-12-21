"""FastAPI dependency providers: the one place routers get their services from.

Unit tests swap these with `app.dependency_overrides` to inject fakes.
"""

import secrets
from collections.abc import Awaitable, Callable
from typing import Annotated

from fastapi import Depends, Header, Request
from pymongo.asynchronous.database import AsyncDatabase

from app.core.config import Settings, get_settings
from app.core.errors import UnauthorizedError
from app.interfaces.embedder import Embedder
from app.interfaces.file_store import FileStore
from app.interfaces.ingest_job_repository import IngestJobRepository
from app.interfaces.jd_reader import JdReader
from app.interfaces.posting_repository import PostingRepository
from app.interfaces.resume_repository import ResumeRepository
from app.interfaces.search_repository import SearchRepository
from app.interfaces.skill_repository import KbCandidateRepository, SkillRepository
from app.repositories.ingest_job_repository import MongoIngestJobRepository
from app.repositories.mongo import Document, ping
from app.repositories.posting_repository import MongoPostingRepository
from app.repositories.resume_repository import MongoResumeRepository
from app.repositories.search_repository import MongoSearchRepository
from app.repositories.skill_repository import MongoKbCandidateRepository, MongoSkillRepository
from app.services.ingest_service import IngestService
from app.services.jd_reader import RulesJdReader
from app.services.kb_service import KbService
from app.services.posting_service import PostingService
from app.services.resume_service import ResumeService
from app.services.search_service import SearchService
from app.services.suggest_service import SuggestService, Vocabulary


def get_database(request: Request) -> AsyncDatabase[Document]:
    db: AsyncDatabase[Document] = request.app.state.db  # set by the lifespan in app.main
    return db


def get_file_store(request: Request) -> FileStore:
    store: FileStore = request.app.state.file_store  # set by the lifespan in app.main
    return store


def get_embedder(request: Request) -> Embedder:
    embedder: Embedder = request.app.state.embedder  # set by the lifespan in app.main
    return embedder


def get_jd_reader(request: Request) -> JdReader | None:
    reader: JdReader | None = request.app.state.jd_reader  # set by the lifespan in app.main
    return reader


def get_db_ping(
    db: AsyncDatabase[Document] = Depends(get_database),
) -> Callable[[], Awaitable[None]]:
    return lambda: ping(db)


def get_resume_repository(
    db: AsyncDatabase[Document] = Depends(get_database),
) -> ResumeRepository:
    return MongoResumeRepository(db)


def get_ingest_job_repository(
    db: AsyncDatabase[Document] = Depends(get_database),
) -> IngestJobRepository:
    return MongoIngestJobRepository(db)


def get_resume_service(
    repo: ResumeRepository = Depends(get_resume_repository),
    files: FileStore = Depends(get_file_store),
) -> ResumeService:
    return ResumeService(repo, files)


def get_ingest_service(
    jobs: IngestJobRepository = Depends(get_ingest_job_repository),
    resumes: ResumeRepository = Depends(get_resume_repository),
    files: FileStore = Depends(get_file_store),
) -> IngestService:
    return IngestService(jobs, resumes, files)


def get_skill_repository(
    db: AsyncDatabase[Document] = Depends(get_database),
) -> SkillRepository:
    return MongoSkillRepository(db)


def get_kb_candidate_repository(
    db: AsyncDatabase[Document] = Depends(get_database),
) -> KbCandidateRepository:
    return MongoKbCandidateRepository(db)


def get_kb_service(
    skills: SkillRepository = Depends(get_skill_repository),
    candidates: KbCandidateRepository = Depends(get_kb_candidate_repository),
    resumes: ResumeRepository = Depends(get_resume_repository),
) -> KbService:
    return KbService(skills, candidates, resumes)


def get_search_repository(
    db: AsyncDatabase[Document] = Depends(get_database),
) -> SearchRepository:
    return MongoSearchRepository(db)


def get_search_service(
    repo: SearchRepository = Depends(get_search_repository),
    kb: KbService = Depends(get_kb_service),
    embedder: Embedder = Depends(get_embedder),
    resumes: ResumeRepository = Depends(get_resume_repository),
) -> SearchService:
    return SearchService(repo, kb, embedder, resumes)


def get_suggest_service(
    request: Request,
    repo: SearchRepository = Depends(get_search_repository),
    skills: SkillRepository = Depends(get_skill_repository),
) -> SuggestService:
    vocabulary: Vocabulary = request.app.state.vocabulary  # set in app.main.create_app
    return SuggestService(repo, skills, vocabulary)


def get_posting_repository(
    db: AsyncDatabase[Document] = Depends(get_database),
) -> PostingRepository:
    return MongoPostingRepository(db)


def get_posting_service(
    repo: PostingRepository = Depends(get_posting_repository),
    resumes: ResumeRepository = Depends(get_resume_repository),
    kb: KbService = Depends(get_kb_service),
    places: SearchRepository = Depends(get_search_repository),
    llm: JdReader | None = Depends(get_jd_reader),
) -> PostingService:
    return PostingService(repo, resumes, kb, RulesJdReader(kb, places), llm)


def require_api_key(
    settings: Annotated[Settings, Depends(get_settings)],
    x_api_key: Annotated[str | None, Header()] = None,
) -> None:
    """Guards write routes. Off when API_KEY is unset (local/mock); config validation
    makes it mandatory in staging and production. One shared key (vs user accounts):
    the portal has a handful of recruiters and no sign-up flow yet."""
    if settings.api_key is None:
        return
    # compare_digest: constant time, so the key can't be guessed byte by byte from timings.
    if x_api_key is None or not secrets.compare_digest(
        x_api_key.encode(), settings.api_key.get_secret_value().encode()
    ):
        raise UnauthorizedError("Missing or wrong X-API-Key header")
