"""Atlas Search implementation of SearchRepository (keyword search, facets, highlights).

One `compound` query does both jobs: `filter` clauses narrow (no effect on score), `should`
clauses rank. The same compound feeds `$search` (results) and `$searchMeta` (counts), so
the facet numbers always describe exactly the results being paged through.
"""

import logging
import re

from pymongo.asynchronous.database import AsyncDatabase
from pymongo.errors import OperationFailure, PyMongoError

from app.core.errors import InputValidationError, UpstreamError
from app.core.limits import FACET_SIZE
from app.models.search import (
    FacetBucket,
    Facets,
    Highlight,
    SearchPlan,
    SearchRow,
    SkillFilter,
    SortOrder,
)
from app.repositories.indexes import KB_SYNONYM_MAPPING, RESUME_SEARCH_INDEX
from app.repositories.mongo import RESUMES, Document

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

# Ranking weights for a known skill in the query. A stated skill beats a certification,
# and both beat a skill only implied through the KB (the user's "match, rank lower").
# Sized against text scores (~2-5 per clause on real resumes), so having more of the
# asked-for skills outranks mentioning the words more often.
DIRECT_BOOST = 10.0
CERT_BOOST = 7.0
PARENT_BOOST = 4.0
# Typo-tolerant text ranks below exact words. A separate clause because Atlas can't combine
# synonyms and fuzzy in one text operator. Fewer expansions per word keep it cheap.
FUZZY_BOOST = 0.5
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

ROW_FIELDS: Document = {
    "external_id": 1,
    "name": 1,
    "headline": 1,
    "location": 1,
    "years_experience": 1,
    "skills": 1,
    "skill_ancestors": 1,
    "skill_categories": 1,
    "unmapped_skills": 1,
    "cert_skills": "$certifications.skills",
    "updated_at": 1,
    "highlights": {"$meta": "searchHighlights"},
    "token": {"$meta": "searchSequenceToken"},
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
    ]


def _boosted(clause: Document, boost: float) -> Document:
    operator, body = next(iter(clause.items()))
    return {operator: {**body, "score": {"boost": {"value": boost}}}}


def rank_clauses(plan: SearchPlan) -> list[Document]:
    clauses: list[Document] = []
    if plan.text:
        text = {"query": plan.text, "path": TEXT_PATHS}
        # matchCriteria "any": with synonyms on, Atlas otherwise reads several words as a
        # phrase ("python engineer" found nothing unless the words were adjacent).
        synonyms = {"synonyms": KB_SYNONYM_MAPPING, "matchCriteria": "any"}
        clauses.append({"text": {**text, **synonyms}})
        fuzzy = {"text": {"query": plan.text, "path": HIGHLIGHT_PATHS, "fuzzy": FUZZY}}
        clauses.append(_boosted(fuzzy, FUZZY_BOOST))
    weights = (("skills", DIRECT_BOOST), ("certifications.skills", CERT_BOOST))
    for path, boost in (*weights, ("skill_ancestors", PARENT_BOOST)):
        clauses += [_boosted({"equals": {"path": path, "value": s}}, boost) for s in plan.skills]
    return clauses


def compound(plan: SearchPlan) -> Document:
    body: Document = {}
    if filters := filter_clauses(plan):
        body["filter"] = filters
    if ranks := rank_clauses(plan):
        body["should"], body["minimumShouldMatch"] = ranks, 1
    # Nothing asked: browse everything (every resume has a name).
    return {"compound": body or {"filter": [{"exists": {"path": "name"}}]}}


def search_stage(plan: SearchPlan, after: str | None) -> Document:
    stage: Document = {"index": RESUME_SEARCH_INDEX, **compound(plan)}
    if plan.text:
        stage["highlight"] = {"path": HIGHLIGHT_PATHS, "maxNumPassages": 1}
    sort = plan.sort
    if sort is SortOrder.RELEVANCE and not (plan.text or plan.skills):
        sort = SortOrder.NEWEST  # nothing to rank by
    if sort in SORTS:
        stage["sort"] = SORTS[sort]
    if after:
        stage["searchAfter"] = after
    return {"$search": stage}


def facet_stage(plan: SearchPlan) -> Document:
    facets = {
        name: {"type": "string", "path": path, "numBuckets": FACET_SIZE}
        for name, path in FACET_PATHS.items()
    }
    return {
        "$searchMeta": {
            "index": RESUME_SEARCH_INDEX,
            "facet": {"operator": compound(plan), "facets": facets},
            "count": {"type": "total"},
        }
    }


def to_highlight(raw: Document) -> Highlight:
    path = raw["path"]
    texts = raw.get("texts", [])
    return Highlight(
        section=path.removeprefix("sections."),
        snippet="".join(t["value"] for t in texts).strip(),
        hits=list(dict.fromkeys(t["value"] for t in texts if t["type"] == "hit")),
    )


def to_row(doc: Document) -> SearchRow:
    raw = sorted(doc.pop("highlights", []), key=lambda h: -h.get("score", 0))
    cert_skills = [s for group in doc.pop("cert_skills", []) for s in group]
    return SearchRow(
        id=str(doc.pop("_id")),
        **doc,
        cert_skills=cert_skills,
        highlights=[to_highlight(h) for h in raw],
    )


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

    async def facets(self, plan: SearchPlan) -> tuple[int, Facets]:
        try:
            metas = [doc async for doc in await self._col.aggregate([facet_stage(plan)])]
        except PyMongoError as exc:
            raise _unavailable(exc) from exc
        return to_facets(metas[0] if metas else {})


def _unavailable(exc: PyMongoError) -> UpstreamError:
    logger.warning("search.failed", extra={"error": type(exc).__name__, "code": _code(exc)})
    return UpstreamError("Search is unavailable right now")


def _code(exc: PyMongoError) -> int | None:
    return exc.code if isinstance(exc, OperationFailure) else None
