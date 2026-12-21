"""Job postings: read a description into requirements, save jobs, keep a shortlist per job.

Reading tries the LLM when one is configured and falls back to the rules on any failure,
so a recruiter always gets requirements to check (the user's choice, 2026-12-20). Either
way skills end up as KB ids where the knowledge base knows them, so the chips, the match
and the search all speak the same ids.
"""

import logging
import time
from datetime import UTC, datetime

from app.core.errors import ConflictError, InputValidationError, NotFoundError, UpstreamError
from app.core.limits import MAX_PAGE_SIZE, MAX_SHORTLIST
from app.interfaces.jd_reader import JdReader
from app.interfaces.posting_repository import PostingRepository
from app.interfaces.resume_repository import ResumeRepository
from app.models.posting import (
    NewPosting,
    Posting,
    PostingPage,
    PostingUpdate,
    ReadResult,
    Requirements,
    ShortlistEntry,
)
from app.services.jd_reader import RulesJdReader
from app.services.kb_graph import term_key
from app.services.kb_service import KbService
from app.services.resume_service import decode_cursor, encode_cursor

logger = logging.getLogger(__name__)

RULES = "rules"


class PostingService:
    def __init__(
        self,
        repo: PostingRepository,
        resumes: ResumeRepository,
        kb: KbService,
        rules: RulesJdReader,
        llm: JdReader | None = None,
    ) -> None:
        self._repo = repo
        self._resumes = resumes
        self._kb = kb
        self._rules = rules
        self._llm = llm

    async def read(self, text: str) -> ReadResult:
        """Requirements from a job description: the LLM's if it answers, else the rules'."""
        started = time.perf_counter()
        read_by, requirements = RULES, None
        if self._llm is not None:
            try:
                requirements = await self._with_ids(await self._llm.read(text))
                read_by = self._llm.name
            except UpstreamError:
                logger.warning("jobs.llm_read_failed")  # the rules answer instead
        if requirements is None:
            requirements = await self._rules.read(text)
        logger.info(
            "jobs.read",
            extra={
                "read_by": read_by,
                "skills": len(requirements.skills),
                "nice_to_have": len(requirements.nice_to_have),
                "latency_ms": round((time.perf_counter() - started) * 1000, 1),
            },
        )
        return ReadResult(requirements=requirements, read_by=read_by)

    async def _with_ids(self, r: Requirements) -> Requirements:
        """Skill and certificate names as KB ids where known; the rest as written."""
        known = await self._kb.lookup([*r.skills, *r.nice_to_have, *r.certifications])

        def ids(terms: list[str]) -> list[str]:
            return list(dict.fromkeys(s.id if (s := known.get(term_key(t))) else t for t in terms))

        return r.model_copy(
            update={
                "skills": ids(r.skills),
                "nice_to_have": ids(r.nice_to_have),
                "certifications": ids(r.certifications),
            }
        )

    async def create(self, posting: NewPosting) -> Posting:
        created = await self._repo.create(posting)
        logger.info("jobs.created", extra={"skills": len(posting.requirements.skills)})
        return created

    async def get(self, posting_id: str) -> Posting:
        """Raises NotFoundError if there is no such job."""
        posting = await self._repo.get(posting_id)
        if posting is None:
            raise NotFoundError(f"No job with id {posting_id}")
        return posting

    async def list_page(self, limit: int, cursor: str | None) -> PostingPage:
        """Recently changed first. Raises InputValidationError on a bad limit or cursor."""
        if not 1 <= limit <= MAX_PAGE_SIZE:
            raise InputValidationError(f"limit must be between 1 and {MAX_PAGE_SIZE}")
        after = decode_cursor(cursor) if cursor else None
        rows = await self._repo.list_page(limit + 1, after)
        items, has_more = rows[:limit], len(rows) > limit
        return PostingPage(items=items, next_cursor=encode_cursor(items[-1]) if has_more else None)

    async def update(self, posting_id: str, change: PostingUpdate) -> Posting:
        """Raises NotFoundError if there is no such job."""
        fields = change.model_dump(exclude_none=True)
        posting = await (
            self._repo.update(posting_id, fields) if fields else self._repo.get(posting_id)
        )
        if posting is None:
            raise NotFoundError(f"No job with id {posting_id}")
        return posting

    async def delete(self, posting_id: str) -> None:
        """Raises NotFoundError if there is no such job."""
        if not await self._repo.delete(posting_id):
            raise NotFoundError(f"No job with id {posting_id}")
        logger.info("jobs.deleted")

    async def shortlist(self, posting_id: str, resume_id: str, note: str) -> Posting:
        """Add a person to the job's shortlist, or change their note.

        Raises NotFoundError for a missing job or resume, ConflictError when the shortlist
        already holds MAX_SHORTLIST people."""
        resume = await self._resumes.get_by_id(resume_id)
        if resume is None:
            raise NotFoundError(f"No resume with id {resume_id}")
        # Name and headline copied in (vs looked up on every read): the list shows who it is
        # in one read. A later name change on the resume isn't reflected; that's rare.
        entry = ShortlistEntry(
            resume_id=resume_id,
            note=note,
            added_at=datetime.now(UTC),
            name=resume.name,
            headline=resume.headline,
        )
        if not await self._repo.put_shortlisted(posting_id, entry, MAX_SHORTLIST):
            posting = await self.get(posting_id)  # raises NotFoundError for a missing job
            raise ConflictError(
                f"The shortlist for {posting.title} already holds {MAX_SHORTLIST} people"
            )
        logger.info("jobs.shortlisted")
        return await self.get(posting_id)

    async def unshortlist(self, posting_id: str, resume_id: str) -> Posting:
        """Raises NotFoundError if there is no such job."""
        if not await self._repo.remove_shortlisted(posting_id, resume_id):
            raise NotFoundError(f"No job with id {posting_id}")
        return await self.get(posting_id)
