"""Relevance of NLP search: precision@10 over labelled queries, plus a sheet to spot-check.

    python -m scripts.relevance_eval --uri "mongodb://localhost:27018/?directConnection=true" \\
        --db recruiter_eval --embedder fastembed

Labels are generated, not hand-made (the user's choice, 2026-12-20): the synthetic resumes'
true profiles are known, so "relevant" is decided from them, as a recruiter would judge a
resume: the asked skills used at work, the asked title held now, years, city, certificate.
The user then spot-checks a few queries' top 10 in docs/eval/spot-check.md, to confirm the
labels judge the way they do. Phase 8 makes precision@10 >= 0.8 part of the gate.

The database must hold resumes from scripts.synthetic_resumes, embedded with the model
being judged (python -m scripts.embed_resumes). Writes the results into docs/relevance.md.
"""

import argparse
import asyncio
import logging
import time
from dataclasses import dataclass
from pathlib import Path

from pymongo.asynchronous.database import AsyncDatabase

from app.adapters.factory import build_embedder
from app.core.config import EmbedderKind, get_settings
from app.core.limits import SEMANTIC_POOL
from app.core.logging import configure_logging
from app.interfaces.embedder import Embedder
from app.models.search import SearchHit, SearchRequest
from app.repositories.mongo import RESUMES, Document
from app.repositories.resume_repository import MongoResumeRepository
from app.repositories.search_repository import MongoSearchRepository
from app.repositories.skill_repository import MongoKbCandidateRepository, MongoSkillRepository
from app.services.kb_service import KbService
from app.services.search_service import SearchService
from scripts.db_target import add_target_args, open_db
from scripts.results import save

logger = logging.getLogger("scripts.relevance_eval")

DOCS = Path(__file__).parents[1] / "docs"
TOP = 10
TARGET = 0.8  # precision@10 the Phase 8 gate asks for
# Shown in full for the user to judge: one of each kind (skill + title, certificate,
# seniority, place, category), including the weakest, so a disagreement shows up.
SPOT_CHECK = (
    "python developer",
    "aws certified devops engineer",
    "junior frontend developer",
    "lead backend engineer",
    "devops engineer in denver",
    "cloud architect in seattle",
    "machine learning data scientist",
    "mid level qa engineer",
)


@dataclass(frozen=True)
class Label:
    """What makes a resume right for `q`. Every condition given must hold."""

    q: str
    used: tuple[str, ...] = ()  # KB ids used at work (a category counts via its skills)
    title: tuple[str, ...] = ()  # any of these in the current job title
    min_years: float | None = None
    max_years: float | None = None
    place: str | None = None  # in the location
    cert: str | None = None  # a certificate for this KB id


LABELS = [
    Label("python developer", used=("python",), title=("developer", "engineer")),
    Label("senior python engineer", used=("python",), title=("engineer",), min_years=5),
    Label("kubernetes", used=("kubernetes",)),
    Label("k8s and terraform", used=("kubernetes", "terraform")),
    Label("docker kubernetes devops engineer", used=("docker", "kubernetes"), title=("devops",)),
    Label("aws certified devops engineer", cert="aws", title=("devops",)),
    Label("gcp certified", cert="gcp"),
    Label("azure certified cloud architect", cert="azure", title=("cloud architect",)),
    Label("terraform certification", cert="terraform"),
    Label("data engineer with spark", used=("spark",), title=("data engineer",)),
    Label("sql data engineer in chicago", used=("sql",), title=("data engineer",), place="chicago"),
    Label("data scientist python", used=("python",), title=("data scientist",)),
    # Role names alone (added 2026-12-20): "data scientist" once ranked data engineers first.
    Label("data scientist", title=("data scientist",)),
    Label("senior data scientist", title=("data scientist",), min_years=5),
    Label("security engineer", title=("security engineer",)),
    Label("machine learning data scientist", used=("ml",), title=("data scientist",)),
    Label("frontend developer react", used=("react",), title=("frontend",)),
    Label("junior frontend developer", title=("frontend",), max_years=2),
    Label("java backend engineer", used=("java",), title=("backend",)),
    Label("nodejs backend", used=("nodejs",), title=("backend",)),
    Label("lead backend engineer", title=("backend",), min_years=8),
    Label("cloud architect in seattle", title=("cloud architect",), place="seattle"),
    Label("cloud engineer with aws 3-5 years", used=("aws",), min_years=3, max_years=5),
    Label("sre in austin", title=("sre",), place="austin"),
    Label("senior sre 5+ years in new york", title=("sre",), min_years=5, place="new york"),
    Label("devops engineer in denver", title=("devops",), place="denver"),
    Label("qa engineer with selenium", used=("selenium",), title=("qa",)),
    Label("mid level qa engineer", title=("qa",), min_years=2, max_years=5),
    Label("product manager 8+ years", title=("product manager",), min_years=8),
    Label("postgresql", used=("postgresql",)),
    Label("aws lambda serverless", used=("aws-lambda",)),
    Label("react native mobile developer", used=("react-native",)),
    Label(
        "software engineer in dallas with go",
        used=("go",),
        title=("software engineer",),
        place="dallas",
    ),
]


def relevant(doc: Document, label: Label) -> bool:
    used = set(doc.get("evidenced_skills", [])) | set(doc.get("evidenced_ancestors", []))
    title = ((doc.get("titles") or {}).get("now") or "").lower()
    years = doc.get("years_experience")
    certs = {s for c in doc.get("certifications", []) for s in c.get("skills", [])}
    checks = [
        set(label.used) <= used,
        not label.title or any(t in title for t in label.title),
        label.min_years is None or (years is not None and years >= label.min_years),
        label.max_years is None or (years is not None and years <= label.max_years),
        label.place is None or label.place in (doc.get("location") or "").lower(),
        label.cert is None or label.cert in certs,
    ]
    return all(checks)


@dataclass
class Judged:
    label: Label
    hits: list[SearchHit]
    right: list[bool]
    available: int  # relevant resumes in the whole set (top 10 can't beat min(10, this))
    ms: float = 0.0  # how long the search took (scripts.tune_pool weighs it against precision)

    @property
    def precision(self) -> float:
        return sum(self.right) / TOP

    @property
    def best(self) -> float:
        """The most a perfect ranking could score: fewer than 10 right resumes may exist."""
        return min(TOP, self.available) / TOP


async def judge(service: SearchService, profiles: dict[str, Document], label: Label) -> Judged:
    start = time.perf_counter()
    page = await service.nlp(SearchRequest(q=label.q, limit=TOP))
    ms = (time.perf_counter() - start) * 1000
    right = [relevant(profiles[h.id], label) for h in page.items]
    available = sum(relevant(d, label) for d in profiles.values())
    return Judged(label, page.items, right, available, ms)


def mean_precision(results: list[Judged]) -> float:
    return sum(r.precision for r in results) / len(results)


def make_service(db: AsyncDatabase[Document], embedder: Embedder, pool: int) -> SearchService:
    resumes = MongoResumeRepository(db)
    kb = KbService(MongoSkillRepository(db), MongoKbCandidateRepository(db), resumes)
    return SearchService(MongoSearchRepository(db), kb, embedder, resumes, pool=pool)


async def load_profiles(db: AsyncDatabase[Document]) -> dict[str, Document]:
    """Each synthetic resume's true profile: the fields the labels judge by."""
    fields = {"evidenced_skills": 1, "evidenced_ancestors": 1, "titles.now": 1}
    fields |= {"years_experience": 1, "location": 1, "certifications.skills": 1}
    return {str(d["_id"]): d async for d in db[RESUMES].find({}, fields)}


def target_embedder(args: argparse.Namespace) -> Embedder:
    settings = get_settings()
    if args.embedder:
        settings = settings.model_copy(update={"embedder": EmbedderKind(args.embedder)})
    return build_embedder(settings)


def render(results: list[Judged], model: str) -> str:
    mean = mean_precision(results)
    lines = [
        f"_Generated by `python -m scripts.relevance_eval` with `{model}` over the "
        f"{len(results)} labelled queries in the script. Relevant = the resume's true profile "
        "fits (asked skills used at work, current title, years, city, certificate)._",
        "",
        f"**Mean precision@{TOP}: {mean:.2f}** (Phase 8 target: {TARGET})",
        "",
        "| Query | Precision@10 | Best possible | Relevant resumes in the set |",
        "|---|---|---|---|",
    ]
    lines += [
        f"| `{r.label.q}` | {r.precision:.1f} | {r.best:.1f} | {r.available} |" for r in results
    ]
    return "\n".join(lines)


def spot_check(results: list[Judged]) -> str:
    lines = [
        "# Relevance spot check",
        "",
        "For each query, mark the **You** column ✓ (a recruiter would want this resume in "
        "the top 10) or ✗. **Label** is what the generated labels decided. Where you and the "
        "label disagree, the labels are judging differently from you: tell me which rows.",
        "",
    ]
    for r in (r for r in results if r.label.q in SPOT_CHECK):
        lines += [
            f"## `{r.label.q}` (precision@10 {r.precision:.1f})",
            "",
            "| # | Match | Current title | Years | Location | Skills | Label | You |",
            "|---|---|---|---|---|---|---|---|",
        ]
        for i, (h, ok) in enumerate(zip(r.hits, r.right, strict=True), start=1):
            total = h.match.total if h.match else "-"
            skills = ", ".join(h.skills[:6])
            lines.append(
                f"| {i} | {total}% | {h.headline or ''} | {h.years_experience} | "
                f"{h.location or ''} | {skills} | {'✓' if ok else '✗'} | |"
            )
        lines.append("")
    return "\n".join(lines)


def write_between(path: Path, body: str, start: str, end: str) -> None:
    text = path.read_text(encoding="utf-8") if path.exists() else f"{start}\n{end}\n"
    before, rest = text.split(start, 1)
    after = rest.split(end, 1)[1]
    path.write_text(f"{before}{start}\n{body}\n{end}{after}", encoding="utf-8")


async def run(args: argparse.Namespace) -> list[Judged]:
    embedder = target_embedder(args)
    client, db = open_db(args)
    try:
        service = make_service(db, embedder, SEMANTIC_POOL)
        profiles = await load_profiles(db)
        results = [await judge(service, profiles, label) for label in LABELS]
    finally:
        await client.close()
    write_between(DOCS / "relevance.md", render(results, embedder.name), *MARKERS)
    (DOCS / "eval").mkdir(exist_ok=True)
    (DOCS / "eval" / "spot-check.md").write_text(spot_check(results), encoding="utf-8")
    mean = mean_precision(results)
    save(
        "relevance",
        {
            "precision_at_10": round(mean, 3),
            "queries": len(results),
            "resumes": len(profiles),
            "embedder": embedder.name,
        },
    )
    logger.info("eval.done", extra={"queries": len(results), "precision_at_10": round(mean, 3)})
    return results


MARKERS = ("<!-- relevance:start -->", "<!-- relevance:end -->")

if __name__ == "__main__":
    configure_logging()
    parser = argparse.ArgumentParser(description=__doc__)
    add_target_args(parser)
    parser.add_argument("--embedder", choices=[k.value for k in EmbedderKind])
    asyncio.run(run(parser.parse_args()))
