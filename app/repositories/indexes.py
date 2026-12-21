"""Every MongoDB index the app relies on: defined once, created idempotently.

Used by the app at startup, by `python -m scripts.create_indexes`, by the integration
tests and by the index benchmark, so there is only one definition to keep right.
Each index exists for a specific query; the comment names it.
"""

import asyncio
import logging
import time

from pymongo import ASCENDING, DESCENDING, IndexModel
from pymongo.asynchronous.collection import AsyncCollection
from pymongo.asynchronous.database import AsyncDatabase
from pymongo.errors import OperationFailure
from pymongo.operations import SearchIndexModel

from app.repositories.mongo import (
    INGEST_JOBS,
    JOB_POSTINGS,
    KB_CANDIDATES,
    KB_SYNONYMS,
    RESUMES,
    SKILLS,
    Document,
)

logger = logging.getLogger(__name__)

RESUME_INDEXES = [
    # GET /resumes/by-external-id/{id}. Unique, but only for docs that have one:
    # a partial index (vs sparse) is the form Atlas recommends and it also keeps
    # explicit nulls out of the uniqueness check.
    IndexModel(
        [("external_id", ASCENDING)],
        name="ix_resume_external",
        unique=True,
        partialFilterExpression={"external_id": {"$type": "string"}},
    ),
    # GET /resumes (newest first, keyset pagination). _id is the tie-breaker so
    # resumes with the same updated_at still page in a stable order.
    IndexModel([("updated_at", DESCENDING), ("_id", DESCENDING)], name="ix_resume_updated"),
    # KB re-tag: "resumes with skill X" and "resumes with unknown term T".
    IndexModel([("skills", ASCENDING)], name="ix_resume_skills"),
    IndexModel([("unmapped_skills", ASCENDING)], name="ix_resume_unmapped"),
]

INGEST_JOB_INDEXES = [
    # Worker claim: status IN (queued, processing) AND available_at <= now, oldest first.
    # Equality field first, then the range/sort field (ESR rule).
    IndexModel([("status", ASCENDING), ("available_at", ASCENDING)], name="ix_job_claim"),
    # Upload dedupe against jobs still queued/processing/done.
    IndexModel([("sha256", ASCENDING)], name="ix_job_sha"),
]

SKILL_INDEXES = [
    # Term -> skill lookup at ingest. Unique so a term can never mean two skills.
    # Partial because deprecated skills hold no terms, and unique indexes treat every
    # empty array as the same key.
    IndexModel(
        [("terms", ASCENDING)],
        name="ix_skill_terms",
        unique=True,
        partialFilterExpression={"terms": {"$type": "string"}},
    ),
]

KB_CANDIDATE_INDEXES = [
    # Review queue and the proposal job: one status, most-seen first.
    IndexModel([("status", ASCENDING), ("count", DESCENDING)], name="ix_candidate_status"),
]

POSTING_INDEXES = [
    # GET /jobs (recently changed first, keyset pagination like resumes). Single postings
    # and shortlist edits go by _id.
    IndexModel([("updated_at", DESCENDING), ("_id", DESCENDING)], name="ix_posting_updated"),
]

INDEXES = {
    RESUMES: RESUME_INDEXES,
    INGEST_JOBS: INGEST_JOB_INDEXES,
    SKILLS: SKILL_INDEXES,
    KB_CANDIDATES: KB_CANDIDATE_INDEXES,
    JOB_POSTINGS: POSTING_INDEXES,
}


async def ensure_indexes(db: AsyncDatabase[Document]) -> list[str]:
    """Create any missing indexes. Safe to run repeatedly (no-op when they exist)."""
    names: list[str] = []
    for collection, models in INDEXES.items():
        created = await db[collection].create_indexes(models)
        logger.info("indexes.ensured", extra={"collection": collection, "indexes": created})
        names += created
    return names


# --- Atlas Search (keyword search, facets, highlights) ---

RESUME_SEARCH_INDEX = "resume_search"
KB_SYNONYM_MAPPING = "kb"  # k8s <-> kubernetes, from the knowledge base (kb_synonyms)

TEXT = {"type": "string"}  # lucene.standard: words, any case
# Exact values (filters, facets) in any case. `token` + lowercase (vs a keyword analyzer):
# the same field serves `equals`/`in` filters and facet counts.
EXACT = {"type": "token", "normalizer": "lowercase"}
ID = {"type": "token"}  # KB ids are already lower-case


def _doc(**fields: object) -> Document:
    return {"type": "document", "fields": fields}


# dynamic: False (vs indexing everything): only these fields are searchable, so contact
# details and the embedding never enter the search index, and the index stays small.
RESUME_SEARCH_DEFINITION: Document = {
    "mappings": {
        "dynamic": False,
        "fields": {
            # Lets a word check or a highlight run on just the resumes being scored or shown.
            "_id": {"type": "objectId"},
            "name": TEXT,
            "headline": TEXT,
            "summary": TEXT,
            "location": [TEXT, EXACT],
            "years_experience": {"type": "number"},
            "updated_at": {"type": "date"},
            "skills": ID,
            "skill_ancestors": ID,
            "skill_categories": ID,
            "unmapped_skills": ID,
            "evidenced_skills": ID,
            "evidenced_ancestors": ID,
            # {category: evidenced skill count}; dynamic so every category is a number field
            # the ranking can read (browsing "security" ranks the strongest fits first).
            "category_strength": {"type": "document", "dynamic": True},
            "jobs": _doc(company=[TEXT, EXACT], title=[TEXT, EXACT]),
            # Titles by recency, so the match % can credit the current job most.
            "titles": _doc(
                **{level: [TEXT, EXACT] for level in ("now", "before", "older")},
                **{f"{level}_categories": ID for level in ("now", "before", "older")},
            ),
            "certifications": _doc(name=[TEXT, EXACT], skills=ID),
            "projects": _doc(name=TEXT, description=TEXT),
            "languages": _doc(language=EXACT),
            "education": _doc(school=TEXT, degree=TEXT, field=TEXT),
            "sections": _doc(
                **{s: TEXT for s in ("summary", "experience", "education", "skills")},
                **{s: TEXT for s in ("projects", "certifications", "languages", "other")},
            ),
        },
    },
    "synonyms": [
        {
            "name": KB_SYNONYM_MAPPING,
            "analyzer": "lucene.standard",
            "source": {"collection": KB_SYNONYMS},
        }
    ],
}

# --- Atlas Vector Search (meaning: NLP search and similar resumes) ---

RESUME_VECTOR_INDEX = "resume_vector"
EMBEDDING_DIM = 384  # bge-small-en-v1.5
# Filters the vector search can apply while it searches, so "closest in meaning" is
# among the resumes the search's filters allow. Only filters stored exactly as the search
# index reads them (ids, numbers); the rest narrow the keyword side only.
VECTOR_FILTER_PATHS = (
    "years_experience",
    "skills",
    "skill_ancestors",
    "skill_categories",
    "unmapped_skills",
    "certifications.skills",
)


def vector_definition(dim: int) -> Document:
    # cosine (vs dotProduct): the same ranking for unit vectors, and it still works if a
    # future model's vectors aren't normalised.
    vector = {"type": "vector", "path": "embedding", "numDimensions": dim, "similarity": "cosine"}
    return {"fields": [vector, *({"type": "filter", "path": p} for p in VECTOR_FILTER_PATHS)]}


def search_indexes(dim: int) -> dict[str, list[SearchIndexModel]]:
    return {
        RESUMES: [
            SearchIndexModel(definition=RESUME_SEARCH_DEFINITION, name=RESUME_SEARCH_INDEX),
            SearchIndexModel(
                definition=vector_definition(dim), name=RESUME_VECTOR_INDEX, type="vectorSearch"
            ),
        ],
    }


SEARCH_NOT_ENABLED = 31082  # plain MongoDB (no Atlas Search), e.g. a local mongod


def contains(actual: object, wanted: object) -> bool:
    """True if `actual` has everything in `wanted`. Atlas echoes a stored definition with
    its defaults filled in (indexOptions, norms, ...), so equality would always differ.
    Trade-off: a field *removed* from our definition isn't noticed; drop the index by hand."""
    if isinstance(wanted, dict):
        return isinstance(actual, dict) and all(
            k in actual and contains(actual[k], v) for k, v in wanted.items()
        )
    if isinstance(wanted, list):
        return (
            isinstance(actual, list)
            and len(actual) == len(wanted)
            and all(any(contains(a, w) for a in actual) for w in wanted)
        )
    return actual == wanted


async def ensure_search_indexes(db: AsyncDatabase[Document], dim: int = EMBEDDING_DIM) -> list[str]:
    """Create missing search indexes and update changed ones; returns their names.

    Atlas builds them in the background (seconds for 11k resumes), so this returns before
    they are queryable. On a MongoDB without Atlas Search it logs a warning and returns
    nothing: the rest of the app still works, and keyword search answers 502."""
    changed: list[str] = []
    try:
        for collection, models in search_indexes(dim).items():
            changed += await _ensure_search(db, collection, models)
    except OperationFailure as exc:
        if exc.code != SEARCH_NOT_ENABLED:
            raise
        logger.warning("search.indexes_unavailable", extra={"reason": "atlas_search_missing"})
        return []
    logger.info("search.indexes_ensured", extra={"changed": changed})
    return changed


async def _ensure_search(
    db: AsyncDatabase[Document], collection: str, models: list[SearchIndexModel]
) -> list[str]:
    col = db[collection]
    existing = {ix["name"]: ix async for ix in await col.list_search_indexes()}
    changed: list[str] = []
    for model in models:
        name, definition = model.document["name"], model.document["definition"]
        current = existing.get(name)
        if current is None:
            await col.create_search_index(model)
        elif not contains(current.get("latestDefinition"), definition):
            await col.update_search_index(name, definition)
        else:
            continue
        changed.append(name)
    return changed


async def _synonyms_ready(col: AsyncCollection[Document]) -> bool:
    """Synonyms sync separately from documents, and Atlas doesn't list their state with
    the index: a query that uses them fails until they are ready."""
    text = {"query": "probe", "path": "name", "synonyms": KB_SYNONYM_MAPPING}
    probe: list[Document] = [
        {"$search": {"index": RESUME_SEARCH_INDEX, "text": text}},
        {"$limit": 1},
    ]
    try:
        [_ async for _ in await col.aggregate(probe)]
    except OperationFailure as exc:
        if "synonym" in str(exc).lower():
            return False
        raise
    return True


async def wait_until_searchable(db: AsyncDatabase[Document], count: int, timeout_s: float) -> None:
    """Wait until every resume search index is queryable and the keyword one holds
    `count` resumes.

    Atlas Search builds in the background and trails writes by about a second, so the
    benchmark and the tests call this before searching. Raises TimeoutError."""
    col = db[RESUMES]
    # count "total": the default "lowerBound" stops counting exactly at 1,000.
    exists = {"exists": {"path": "name"}, "count": {"type": "total"}}
    stage = {"$searchMeta": {"index": RESUME_SEARCH_INDEX, **exists}}
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        indexes = [ix async for ix in await col.list_search_indexes()]
        if indexes and all(ix.get("queryable") for ix in indexes):
            meta = [m async for m in await col.aggregate([stage])]
            if meta and meta[0]["count"]["total"] == count and await _synonyms_ready(col):
                return
        await asyncio.sleep(0.5)
    raise TimeoutError(f"search index did not reach {count} resumes in {timeout_s:.0f}s")
