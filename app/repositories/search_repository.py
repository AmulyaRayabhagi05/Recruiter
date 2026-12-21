"""Atlas Search implementation of SearchRepository (keyword search, facets, highlights,
and the vector search that finds the resumes closest in meaning).

One `compound` query does both jobs: `filter` clauses narrow (no effect on score), `should`
clauses rank. The same compound feeds `$search` (results) and `$searchMeta` (counts), so
the facet numbers always describe exactly the results being paged through.
"""

import logging
import re

from bson import ObjectId
from pymongo.asynchronous.database import AsyncDatabase
from pymongo.errors import OperationFailure, PyMongoError

from app.core.errors import InputValidationError, UpstreamError
from app.core.limits import FACET_SIZE, SUGGEST_VOCAB
from app.models.search import (
    FacetBucket,
    Facets,
    Highlight,
    ScoreClause,
    ScoreTest,
    SearchPlan,
    SearchRow,
    SkillFilter,
    SortOrder,
    TestKind,
    TextHits,
    TextWhere,
)
from app.repositories.indexes import (
    KB_SYNONYM_MAPPING,
    RESUME_SEARCH_INDEX,
    RESUME_VECTOR_INDEX,
)
from app.repositories.mongo import RESUMES, Document
from app.repositories.resume_repository import TAG_FIELDS

logger = logging.getLogger(__name__)

TEXT_PATHS = [
    "name",
    "headline",
    "summary",
    "jobs.title",
    "jobs.company",
    "certifications.name",
    "projects.name",
    "projects.description",
    "education.school",
    "education.field",
    "sections.experience",
    "sections.skills",
    "sections.projects",
    "sections.certifications",
    "sections.education",
    "sections.other",
]
# Snippets and typo matching use only the raw section text (plus headline and summary):
# it already holds every word of the resume, and each extra highlighted path costs time.
# At 11k resumes, highlighting all of TEXT_PATHS doubled search latency.
HIGHLIGHT_PATHS = [
    "headline",
    "summary",
    *(p for p in TEXT_PATHS if p.startswith("sections.")),
]
WORK_PATHS = ["sections.experience", "sections.projects"]  # where a skill counts as used

# Typo tolerance for text tests. Fewer expansions per word keep it cheap.
FUZZY = {"maxEdits": 1, "prefixLength": 3, "maxExpansions": 10}

SORTS: dict[SortOrder, Document] = {
    SortOrder.NEWEST: {"updated_at": -1},
    SortOrder.EXPERIENCE: {"years_experience": -1, "updated_at": -1},
}

FACET_PATHS = {
    "categories": "skill_categories",
    "skills": "skills",
    "locations": "location",
    "companies": "jobs.company",
    "certifications": "certifications.skills",
    "languages": "languages.language",
}

# Terms the search box completes, by kind. The current title only: older titles would
# suggest roles people have left.
VOCAB_PATHS = {"skill": "skills", "title": "titles.now", "location": "location"}

ROW_FIELDS: Document = {
    "external_id": 1,
    "name": 1,
    "headline": 1,
    "location": 1,
    "years_experience": 1,
    **TAG_FIELDS,
    "jobs": 1,  # titles and dates, for the title-fit part of the match
    "cert_skills": "$certifications.skills",
    "updated_at": 1,
    "highlights": {"$meta": "searchHighlights"},
    "token": {"$meta": "searchSequenceToken"},
    "score": {"$meta": "searchScore"},
}
TEXT_WHERE_PATHS = {
    TextWhere.ANYWHERE: HIGHLIGHT_PATHS,
    TextWhere.WORK: WORK_PATHS,
    TextWhere.TITLE_NOW: ["titles.now"],
    TextWhere.TITLE_BEFORE: ["titles.before"],
    TextWhere.TITLE_OLDER: ["titles.older"],
}
FIELD_PATHS = {"cert_skills": "certifications.skills"}  # row field -> index path, if different
# Text tests answered per query for the page: each gets a power-of-two score and the sum
# says which held. Scores are 32-bit floats, exact for integers up to 2^24.
MAX_BITS = 24
HIGHLIGHT = {"path": HIGHLIGHT_PATHS, "maxNumPassages": 1}
HITS = {
    "$project": {
        "_id": 1,
        "score": {"$meta": "searchScore"},
        "highlights": {"$meta": "searchHighlights"},
    }
}

_BAD_TOKEN = re.compile(r"searchAfter|sequence token|token", re.IGNORECASE)


def _in(path: str, values: list[str]) -> Document:
    return {"in": {"path": path, "value": values}}


def _any_of(clauses: list[Document]) -> Document:
    return {"compound": {"should": clauses, "minimumShouldMatch": 1}}


def skill_clause(required: SkillFilter) -> Document:
    """Stated, implied (aws for cloud), certified, or a term the KB doesn't know yet."""
    clauses = [_in("unmapped_skills", [required.term])]
    if required.ids:
        paths = ("skills", "skill_ancestors", "certifications.skills")
        clauses = [_in(p, required.ids) for p in paths] + clauses
    return _any_of(clauses)


def cert_clauses(plan: SearchPlan) -> list[Document]:
    certs = {"certifications.skills": plan.cert_skills, "certifications.name": plan.cert_names}
    wanted = [_in(path, values) for path, values in certs.items() if values]
    return [_any_of(wanted)] if wanted else []


def years_clauses(plan: SearchPlan) -> list[Document]:
    years = {k: v for k, v in (("gte", plan.min_years), ("lte", plan.max_years)) if v is not None}
    return [{"range": {"path": "years_experience", **years}}] if years else []


def place_clauses(plan: SearchPlan) -> list[Document]:
    # A phrase (vs exact value): "austin" read from a query matches "Austin, TX".
    phrases = [{"phrase": {"query": p, "path": "location"}} for p in plan.places]
    return [_any_of(phrases)] if phrases else []


def filter_clauses(plan: SearchPlan) -> list[Document]:
    exact = {
        "skill_categories": plan.categories,
        "jobs.company": plan.companies,
        "jobs.title": plan.titles,
        "location": plan.locations,
    }
    return [
        *(skill_clause(s) for s in plan.required_skills),
        *(_in(path, values) for path, values in exact.items() if values),
        *({"equals": {"path": "languages.language", "value": v}} for v in plan.languages),
        *cert_clauses(plan),
        *years_clauses(plan),
        *place_clauses(plan),
    ]


def text_clauses(query: str, paths: list[str], fuzzy_paths: list[str]) -> list[Document]:
    """The words with KB synonyms, and separately with one typo allowed (Atlas can't
    combine synonyms and fuzzy in one operator)."""
    # matchCriteria "any": with synonyms on, Atlas otherwise reads several words as a
    # phrase ("python engineer" found nothing unless the words were adjacent).
    synonyms = {"synonyms": KB_SYNONYM_MAPPING, "matchCriteria": "any"}
    return [
        {"text": {"query": query, "path": paths, **synonyms}},
        {"text": {"query": query, "path": fuzzy_paths, "fuzzy": FUZZY}},
    ]


def operator_of(test: ScoreTest) -> Document:
    """One match-% question as an Atlas operator."""
    if test.kind is TestKind.HAS:
        return {"equals": {"path": FIELD_PATHS.get(test.field, test.field), "value": test.value}}
    if test.kind is TestKind.STRENGTH:
        bounds = {"gte": test.low, **({"lte": test.high} if test.high is not None else {})}
        return {"range": {"path": f"category_strength.{test.value}", **bounds}}
    if test.kind is TestKind.TEXT:
        paths = TEXT_WHERE_PATHS[test.where]
        every_word = [_any_of(text_clauses(w, paths, paths)) for w in test.value.split()]
        return {"compound": {"must": every_word}}
    if test.kind is TestKind.EXACT_TITLE:
        return _in(TEXT_WHERE_PATHS[test.where][0], [test.value])
    if test.kind is TestKind.YEARS:
        bounds = {"gte": test.low, **({"lte": test.high} if test.high is not None else {})}
        return {"range": {"path": "years_experience", **bounds}}
    if test.kind is TestKind.AMONG:
        return _among(list(test.values))
    return {"exists": {"path": "name"}}  # ALWAYS: every resume has a name


def _constant(operator: Document, points: float) -> Document:
    return {"compound": {"must": [operator], "score": {"constant": {"value": points}}}}


def score_operator(clause: ScoreClause) -> Document:
    body: Document = {"must": [operator_of(t) for t in clause.must]}
    if clause.must_not:
        body["mustNot"] = [operator_of(t) for t in clause.must_not]
    return {"compound": {**body, "score": {"constant": {"value": clause.points}}}}


def query_match(plan: SearchPlan) -> list[Document]:
    """With query text, a result must match it: its words (synonyms, typos) or a skill it
    names. This narrows only; the score comes from the match-% clauses."""
    if not plan.text:
        return []
    clauses = text_clauses(plan.text, TEXT_PATHS, HIGHLIGHT_PATHS)
    if plan.skills:
        paths = ("skills", "skill_ancestors", "certifications.skills")
        clauses += [_in(p, plan.skills) for p in paths]
    return [_any_of(clauses)]


def _among(ids: list[str]) -> Document:
    return {"in": {"path": "_id", "value": [ObjectId(i) for i in ids]}}


def compound(plan: SearchPlan, scored: bool = True) -> Document:
    """The search's query. `scored=False` is for counting: with a filter present the score
    clauses (none required) can't change which resumes match, only their order, so they
    are left out; that halved the facet count's time (measured 25 -> 13 ms, NLP 47 -> 20)."""
    body: Document = {}
    if filters := [*filter_clauses(plan), *query_match(plan)]:
        body["filter"] = filters
    if plan.scoring and (scored or not filters):
        # Every result is scored by the clauses it meets; none is required.
        body["should"] = [score_operator(c) for c in plan.scoring]
        body["minimumShouldMatch"] = 0
    if plan.exclude_ids:
        body["mustNot"] = [_among(plan.exclude_ids)]
    # Nothing asked: browse everything (every resume has a name).
    return {"compound": body or {"filter": [{"exists": {"path": "name"}}]}}


def search_stage(plan: SearchPlan, after: str | None) -> Document:
    stage: Document = {"index": RESUME_SEARCH_INDEX, **compound(plan)}
    if plan.text and not plan.scoring:
        stage["highlight"] = HIGHLIGHT
    if plan.sort is not SortOrder.RELEVANCE or not plan.scoring:
        stage["sort"] = SORTS.get(plan.sort, SORTS[SortOrder.NEWEST])
    # Relevance: Atlas returns by score, which is the match %. No explicit sort (an added
    # newest-first tiebreak cost ~12 ms); ties keep the engine's stable order for paging.
    if after:
        stage["searchAfter"] = after
    return {"$search": stage}


def text_hits_stage(ids: list[str], tests: list[ScoreTest]) -> Document:
    should = [_constant(operator_of(t), float(2**i)) for i, t in enumerate(tests)]
    body = {"filter": [_among(ids)], "should": should, "minimumShouldMatch": 1}
    # Highlights come from here, not the main search: there they would be computed against
    # every match-% clause, which doubled its time; here only for the page, on the asked words.
    return {"$search": {"index": RESUME_SEARCH_INDEX, "compound": body, "highlight": HIGHLIGHT}}


def decode_hits(score: float, tests: list[ScoreTest]) -> set[str]:
    bits = round(score)
    return {t.key for i, t in enumerate(tests) if bits >> i & 1}


def _vector_skill(required: SkillFilter) -> Document:
    """Has the required skill, the same ways as skill_clause (in the vector index's syntax)."""
    ways: list[Document] = [{"unmapped_skills": {"$in": [required.term]}}]
    if required.ids:
        paths = ("skills", "skill_ancestors", "certifications.skills")
        ways += [{path: {"$in": required.ids}} for path in paths]
    return {"$or": ways}


def vector_filter(plan: SearchPlan) -> Document | None:
    """The plan's filters the vector index can apply (ids and years; see
    indexes.VECTOR_FILTER_PATHS). The rest only narrow the keyword side, so the pool of
    closest resumes may include some the search then filters out: never too few."""
    years = {k: v for k, v in (("$gte", plan.min_years), ("$lte", plan.max_years)) if v is not None}
    clauses: list[Document] = [{"years_experience": years}] if years else []
    if plan.categories:
        clauses.append({"skill_categories": {"$in": plan.categories}})
    clauses += [_vector_skill(r) for r in plan.required_skills]
    # A certificate asked by exact name can't be checked here: then no certificate filter.
    if plan.cert_skills and not plan.cert_names:
        clauses.append({"certifications.skills": {"$in": plan.cert_skills}})
    if len(clauses) > 1:
        return {"$and": clauses}
    return clauses[0] if clauses else None


def vector_stage(vector: list[float], plan: SearchPlan, limit: int) -> Document:
    # exact (vs approximate HNSW): every resume is compared, so the pool is the true
    # nearest and the same on every page. ~30 ms at 11k resumes; past ~100k switch to
    # numCandidates (approximate), measured at recall 1.0 for this pool size.
    stage: Document = {
        "index": RESUME_VECTOR_INDEX,
        "path": "embedding",
        "queryVector": vector,
        "exact": True,
        "limit": limit,
    }
    if (where := vector_filter(plan)) is not None:
        stage["filter"] = where
    return {"$vectorSearch": stage}


VECTOR_SCORE = {"$project": {"_id": 1, "score": {"$meta": "vectorSearchScore"}}}


def place_stage(candidates: list[str]) -> Document:
    """Which candidate is a real place: the earlier (preferred) a candidate, the bigger
    its power-of-two score, so the best-scoring resume's top bit names the preferred
    candidate any resume's location contains, in one query."""
    top = len(candidates) - 1
    should = [
        _constant({"phrase": {"query": c, "path": "location"}}, float(2 ** (top - i)))
        for i, c in enumerate(candidates)
    ]
    body = {"should": should, "minimumShouldMatch": 1}
    return {"$search": {"index": RESUME_SEARCH_INDEX, "compound": body}}


def facet_stage(plan: SearchPlan) -> Document:
    facets = {
        name: {"type": "string", "path": path, "numBuckets": FACET_SIZE}
        for name, path in FACET_PATHS.items()
    }
    return {
        "$searchMeta": {
            "index": RESUME_SEARCH_INDEX,
            "facet": {"operator": compound(plan, scored=False), "facets": facets},
            "count": {"type": "total"},
        }
    }


def vocabulary_stage() -> Document:
    facets = {
        kind: {"type": "string", "path": path, "numBuckets": SUGGEST_VOCAB}
        for kind, path in VOCAB_PATHS.items()
    }
    every = {"exists": {"path": "name"}}
    return {
        "$searchMeta": {
            "index": RESUME_SEARCH_INDEX,
            "facet": {"operator": every, "facets": facets},
        }
    }


def to_vocabulary(meta: Document) -> dict[str, list[FacetBucket]]:
    buckets = meta.get("facet", {})
    return {
        kind: [
            FacetBucket(value=b["_id"], count=b["count"])
            for b in buckets.get(kind, {}).get("buckets", [])
        ]
        for kind in VOCAB_PATHS
    }


def to_highlight(raw: Document) -> Highlight:
    path = raw["path"]
    texts = raw.get("texts", [])
    return Highlight(
        section=path.removeprefix("sections."),
        snippet="".join(t["value"] for t in texts).strip(),
        hits=list(dict.fromkeys(t["value"] for t in texts if t["type"] == "hit")),
    )


def highlights_of(doc: Document) -> list[Highlight]:
    """Best-scoring passage first."""
    raw = sorted(doc.pop("highlights", []), key=lambda h: -h.get("score", 0))
    return [to_highlight(h) for h in raw]


def to_row(doc: Document) -> SearchRow:
    highlights = highlights_of(doc)
    cert_skills = [s for group in doc.pop("cert_skills", []) for s in group]
    return SearchRow(id=str(doc.pop("_id")), **doc, cert_skills=cert_skills, highlights=highlights)


def to_facets(meta: Document) -> tuple[int, Facets]:
    buckets = meta.get("facet", {})
    return meta.get("count", {}).get("total", 0), Facets(
        **{
            name: [FacetBucket(value=b["_id"], count=b["count"]) for b in buckets[name]["buckets"]]
            for name in FACET_PATHS
            if name in buckets
        }
    )


class MongoSearchRepository:
    def __init__(self, db: AsyncDatabase[Document]) -> None:
        self._col = db[RESUMES]

    async def search(self, plan: SearchPlan, limit: int, after: str | None) -> list[SearchRow]:
        pipeline = [search_stage(plan, after), {"$limit": limit}, {"$project": ROW_FIELDS}]
        try:
            return [to_row(doc) async for doc in await self._col.aggregate(pipeline)]
        except OperationFailure as exc:
            if after and _BAD_TOKEN.search(str(exc)):
                raise InputValidationError("Invalid cursor") from exc
            raise _unavailable(exc) from exc
        except PyMongoError as exc:
            raise _unavailable(exc) from exc

    async def text_hits(self, ids: list[str], tests: list[ScoreTest]) -> dict[str, TextHits]:
        if not ids or not tests:
            return {}
        chunks = [tests[i : i + MAX_BITS] for i in range(0, len(tests), MAX_BITS)]
        found: dict[str, TextHits] = {}
        for chunk in chunks:
            for doc in await self._run([text_hits_stage(ids, chunk), {"$limit": len(ids)}, HITS]):
                hits = found.setdefault(str(doc["_id"]), TextHits())
                hits.keys |= decode_hits(doc["score"], chunk)
                hits.highlights = hits.highlights or highlights_of(doc)
        return found

    async def closest(
        self, vector: list[float], plan: SearchPlan, limit: int
    ) -> list[tuple[str, float]]:
        docs = await self._run([vector_stage(vector, plan, limit), VECTOR_SCORE])
        # Atlas scores cosine as (1 + cos) / 2; the meaning scale is in plain cosine.
        return [(str(d["_id"]), 2 * d["score"] - 1) for d in docs]

    async def known_place(self, candidates: list[str]) -> str | None:
        candidates = candidates[:MAX_BITS]
        if not candidates:
            return None
        docs = await self._run([place_stage(candidates), {"$limit": 1}, HITS])
        if not docs:
            return None
        score: float = docs[0]["score"]
        return candidates[len(candidates) - round(score).bit_length()]

    async def _run(self, pipeline: list[Document]) -> list[Document]:
        try:
            return [doc async for doc in await self._col.aggregate(pipeline)]
        except PyMongoError as exc:
            raise _unavailable(exc) from exc

    async def facets(self, plan: SearchPlan) -> tuple[int, Facets]:
        try:
            metas = [doc async for doc in await self._col.aggregate([facet_stage(plan)])]
        except PyMongoError as exc:
            raise _unavailable(exc) from exc
        return to_facets(metas[0] if metas else {})

    async def vocabulary(self) -> dict[str, list[FacetBucket]]:
        metas = await self._run([vocabulary_stage()])
        return to_vocabulary(metas[0] if metas else {})


def _unavailable(exc: PyMongoError) -> UpstreamError:
    logger.warning("search.failed", extra={"error": type(exc).__name__, "code": _code(exc)})
    return UpstreamError("Search is unavailable right now")


def _code(exc: PyMongoError) -> int | None:
    return exc.code if isinstance(exc, OperationFailure) else None
