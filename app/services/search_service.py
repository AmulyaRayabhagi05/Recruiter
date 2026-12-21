"""Search: read what was asked, search, explain each result. Three ways to ask:

- **keyword**: "aws k8s fintech" is read as the skills aws and kubernetes plus the word
  "fintech", exactly as typed.
- **NLP**: the same, plus phrases ("5+ years", "in Austin", "AWS certified" filter;
  "senior" scores) and meaning: resumes close to the query's meaning earn up to 15 of 100.
- **similar**: resumes like one resume (its used skills, years, current title, meaning).
- **job**: resumes against a job description's requirements, as read and edited by the
  recruiter: required skills, nice-to-haves (a smaller bonus), title, years, places, certs.

What was asked becomes the match-% clauses (app/services/match_score.py); the search engine
scores every result by them, so relevance order is match % order on every page. The
results shown are explained by the same clauses, and highlights show where words matched.
"""

import asyncio
import logging
import time
from dataclasses import dataclass, replace
from difflib import SequenceMatcher

from app.core.errors import InputValidationError, NotFoundError
from app.core.limits import MAX_HIGHLIGHTS, MAX_SIMILAR_SKILLS, SEMANTIC_POOL
from app.interfaces.embedder import Embedder
from app.interfaces.resume_repository import ResumeRepository
from app.interfaces.search_repository import SearchRepository
from app.models.posting import MatchRequest, Requirements
from app.models.resume import Resume
from app.models.search import (
    Facets,
    MatchScore,
    QueryUnderstanding,
    ScoreClause,
    SearchFilters,
    SearchHit,
    SearchPage,
    SearchPlan,
    SearchRequest,
    SearchRow,
    SimilarRequest,
    SkillFilter,
    SortOrder,
    TextHits,
)
from app.models.skill import Skill, SkillKind
from app.services.kb_graph import ngram_keys, term_key
from app.services.kb_service import KbService, skill_terms
from app.services.match_score import (
    QUERY_SCALE,
    RESUME_SCALE,
    Asked,
    Concept,
    MeaningScale,
    closeness_of,
    explain,
    score_clauses,
    text_tests,
)
from app.services.query_phrases import (
    Phrases,
    cert_spans,
    cert_subject,
    place_candidates,
    place_runs,
    read_phrases,
    without_cert_markers,
    without_place,
    without_words,
)

logger = logging.getLogger(__name__)

# Words that carry no meaning in a resume search. Without this, "python and aws" would
# match every resume containing "and" (the text clause matches any word), and a
# conversational query ("i want someone who worked with rag") would list "i, want,
# someone, worked" as missing. Never a skill word: "go", "r" and "c" are languages.
STOPWORDS = frozenset(
    {"a", "an", "and", "or", "the", "of", "in", "on", "at", "for", "to", "with", "by"}
    | {"from", "as", "is", "are", "be", "who", "has", "have", "had", "was", "were", "been"}
    | {"experience", "experienced", "year", "years", "yrs"}
    # the recruiter talking: "i'm looking for someone who ..."
    | {"i", "im", "me", "my", "we", "our", "us", "you", "your", "they", "their", "them"}
    | {"want", "wants", "need", "needs", "looking", "look", "find", "search", "hire"}
    | {"hiring", "someone", "somebody", "anyone", "person", "people", "candidate"}
    | {"candidates", "applicant", "applicants"}
    | {"maybe", "please", "like", "would", "could", "should", "can", "will", "also"}
    | {"really", "very", "ideally", "preferably", "prefer", "preferred", "some", "any"}
    | {"that", "this", "these", "those", "it", "its", "which", "whose", "whom", "but"}
    | {"if", "so", "do", "does", "did", "not", "just", "more", "than", "about", "into"}
    | {"good", "great", "strong", "solid", "plus", "etc", "knows", "know", "knowledge"}
    | {"worked", "working", "work", "works", "skilled", "skills", "skill", "background"}
    | {"familiar", "familiarity", "using", "use", "used", "role", "position", "job"}
    # asking for results ("give me python developers", "show all data engineers")
    | {"give", "gives", "show", "shows", "get", "gets", "got", "bring", "send", "list", "tell"}
    | {"help", "make", "let", "lets", "see", "fetch", "pull", "return", "provide", "suggest"}
    | {"recommend", "match", "matches", "matching", "results", "result", "profiles", "profile"}
    # the rest of the common English function words (as in standard stopword lists),
    # leaving out any that is also a tech term ("it", "go", "r", "c")
    | {"all", "each", "every", "both", "few", "many", "much", "most", "other", "others"}
    | {"such", "only", "own", "same", "too", "no", "nor", "there", "here", "where", "when"}
    | {"why", "how", "what", "whats", "while", "once", "again", "further", "then", "now"}
    | {"he", "she", "him", "her", "his", "hers", "himself", "herself", "itself", "myself"}
    | {"yours", "ours", "theirs", "themselves", "ourselves", "yourself", "yourselves"}
    | {"am", "being", "having", "doing", "may", "might", "must", "shall", "ought"}
    | {"up", "down", "out", "off", "over", "under", "above", "below", "between", "through"}
    | {"during", "before", "after", "against", "among", "around", "within", "without"}
    | {"because", "until", "since", "though", "although", "whether", "either", "neither"}
    | {"well", "even", "still", "yet", "already", "always", "often", "ever", "never"}
)
# Long words of the recruiter talking, for catching their typos ("experinece", "somone").
# 0.85 keeps real words that merely look alike ("experiment" scores 0.80 against
# "experience"). Only these, not every stopword: "profiler" is 0.93 against "profile" and
# "providers" 0.88 against "provide", and both are real search terms.
_TYPO_PRONE = (
    "experience", "experienced", "looking", "someone", "somebody", "candidate", "candidates",
    "applicant", "applicants", "preferably", "preferred", "ideally", "knowledge", "familiar",
    "familiarity", "background", "worked", "working", "skilled", "hiring", "really", "please",
)  # fmt: skip
_LONG_STOPWORDS = tuple(w for w in _TYPO_PRONE if len(w) >= 6)
TYPO_RATIO = 0.85

CARD_FIELDS = set(SearchHit.model_fields) - {"match", "highlights"}
# Engine score vs the explained total: they come from the same clauses, so a gap means a
# bug (or float rounding at a .5 boundary). Logged, never shown.
DRIFT_TOLERANCE = 0.51
SIMILAR_YEARS = 2  # "similar experience": within this many years either way


@dataclass(frozen=True)
class Paging:
    limit: int
    cursor: str | None
    min_match: int | None


def exact(values: list[str]) -> list[str]:
    """Exact-match filter values: the search index lower-cases the stored side too."""
    return [v.strip().lower() for v in values]


def is_filler(word: str) -> bool:
    """A stopword, or a typo of a long one."""
    if word in STOPWORDS:
        return True
    return len(word) >= 5 and any(
        SequenceMatcher(None, word, w).ratio() >= TYPO_RATIO for w in _LONG_STOPWORDS
    )


def meaningful(words: list[str]) -> list[str]:
    return [w for w in words if not is_filler(w)]


def card(row: SearchRow, match: MatchScore | None) -> SearchHit:
    return SearchHit(
        **row.model_dump(include=CARD_FIELDS),
        match=match,
        highlights=row.highlights[:MAX_HIGHLIGHTS],
    )


def filter_plan(f: SearchFilters, known: dict[str, Skill]) -> SearchPlan:
    """Filters resolved through the KB: "AWS" and "Amazon Web Services" both mean aws."""

    def skill_of(value: str) -> Skill | None:
        return known.get(term_key(value))

    return SearchPlan(
        required_skills=[
            SkillFilter(ids=[s.id] if (s := skill_of(v)) else [], term=term_key(v))
            for v in f.skills
        ],
        categories=[s.id if (s := skill_of(v)) else term_key(v) for v in f.categories],
        cert_skills=[s.id for v in f.certifications if (s := skill_of(v))],
        cert_names=exact([v for v in f.certifications if not skill_of(v)]),
        companies=exact(f.companies),
        titles=exact(f.titles),
        locations=exact(f.locations),
        languages=exact(f.languages),
        min_years=f.min_years,
        max_years=f.max_years,
    )


def filter_concepts(plan: SearchPlan, known: dict[str, Skill]) -> list[Concept]:
    by_id = {s.id: s for s in known.values()}
    skills = [
        Concept(by_id[s.ids[0]].name, s.ids[0]) if s.ids else Concept(s.term)
        for s in plan.required_skills
    ]
    categories = [
        Concept(by_id[c].name if c in by_id else c, c, category=True) for c in plan.categories
    ]
    return skills + categories


# Words that name a job: a category right before one describes the role, not a skill.
ROLE_NOUNS = frozenset(
    {"engineer", "engineers", "scientist", "scientists", "analyst", "analysts", "developer"}
    | {"developers", "architect", "architects", "manager", "managers", "administrator"}
    | {"admin", "specialist", "specialists", "consultant", "designer", "designers"}
)


def role_categories(skills: list[Skill], text: str | None) -> list[str]:
    """Categories the query uses to name a role: "data" in "data scientist", "security"
    in "security engineer". They are judged against job titles, not as skills: otherwise
    "data scientist" ranked data engineers first, since they fit the data category best
    (40 of the 100 points), and no data scientist reached the top 10."""
    padded = f" {term_key(text or '')} "
    return [
        s.id
        for s in skills
        if s.kind is SkillKind.CATEGORY
        and any(f" {t} {noun} " in padded for t in skill_terms(s) for noun in ROLE_NOUNS)
    ]


def query_concepts(skills: list[Skill], roles: list[str]) -> list[Concept]:
    # A category named in the query ("data", "security") is judged by fit, like a
    # category filter, but it scores instead of filtering. One naming the role is a
    # title item instead (see role_categories).
    return [
        Concept(s.name, s.id, category=s.kind is SkillKind.CATEGORY)
        for s in skills
        if s.id not in roles
    ]


def asked_of(
    plan: SearchPlan,
    f: SearchFilters,
    concepts: list[Concept],
    words: list[str],
    roles: list[str] | None = None,
) -> Asked:
    return Asked(
        concepts=concepts,
        words=words,
        titles=plan.titles,
        title_categories=roles or [],
        min_years=f.min_years,
        max_years=f.max_years,
        certifications=bool(f.certifications),
        requirements=bool(f.companies or f.locations or f.languages or plan.places),
    )


def query_plan(
    text: str | None,
    f: SearchFilters,
    sort: SortOrder,
    skills: list[Skill],
    known: dict[str, Skill],
) -> SearchPlan:
    return filter_plan(f, known).model_copy(
        update={
            "text": " ".join(meaningful(term_key(text or "").split())) or None,
            "skills": [s.id for s in skills],
            "sort": sort,
        }
    )


def with_read_filters(f: SearchFilters, phrases: Phrases, certs: list[str]) -> SearchFilters:
    """The request's filters plus those read from the query. Years the request set
    explicitly win over years read from the words."""
    update: dict[str, object] = {"certifications": [*f.certifications, *certs]}
    if f.min_years is None and f.max_years is None:
        update |= {"min_years": phrases.min_years, "max_years": phrases.max_years}
    return f.model_copy(update=update)


def check_min_match(min_match: int | None, sort: SortOrder, clauses: list[ScoreClause]) -> None:
    if min_match is not None and (sort is not SortOrder.RELEVANCE or not clauses):
        raise InputValidationError(
            "min_match needs relevance sort and a query or filters to score against"
        )


def at_least(
    cards: list[SearchHit], min_match: int | None, next_cursor: str | None
) -> tuple[list[SearchHit], str | None]:
    """Results at or above `min_match`. They come highest % first, so the first one
    below the bar ends the list (no further pages)."""
    if min_match is None:
        return cards, next_cursor
    keep = [c for c in cards if c.match and c.match.total >= min_match]
    return keep, next_cursor if len(keep) == len(cards) else None


def with_highlights(row: SearchRow, hits: TextHits | None) -> SearchRow:
    return row.model_copy(update={"highlights": hits.highlights}) if hits else row


def keys_of(hits: TextHits | None) -> set[str]:
    return hits.keys if hits else set()


def drifted(row: SearchRow, match: MatchScore | None) -> bool:
    return bool(match and row.score is not None and abs(row.score - match.total) > DRIFT_TOLERANCE)


def meaning_text(phrases: Phrases, skills: list[Skill], words: list[str]) -> str:
    """What the query means, without the phrases already turned into filters."""
    return " ".join([*phrases.title_words, *(s.name for s in skills), *words])


def similar_asked(source: Resume, plan: SearchPlan, known: dict[str, Skill]) -> Asked:
    """What "like this resume" asks: its skills used at work, its current title's words,
    and years within SIMILAR_YEARS. The user's choice (2026-12-20): by skills and
    experience, plus meaning; not by location, school or the person."""
    skills = [Concept(s, s) for s in source.evidenced_skills[:MAX_SIMILAR_SKILLS]]
    y = source.years_experience
    return Asked(
        concepts=filter_concepts(plan, known) + skills,
        title_words=meaningful(term_key(source.titles.now or "").split()),
        titles=plan.titles,
        min_years=plan.min_years,
        max_years=plan.max_years,
        years_band=None if y is None else (max(0.0, y - SIMILAR_YEARS), y + SIMILAR_YEARS),
        certifications=bool(plan.cert_skills or plan.cert_names),
        requirements=bool(plan.companies or plan.locations or plan.languages),
    )


def job_concepts(terms: list[str], known: dict[str, Skill]) -> list[Concept]:
    """A job's skills as concepts: KB skills by id (a category judged by fit), the rest as
    the words written."""
    out: dict[str, Concept] = {}
    for term in terms:
        s = known.get(term_key(term))
        c = Concept(s.name, s.id, s.kind is SkillKind.CATEGORY) if s else Concept(term_key(term))
        out.setdefault(c.skill or c.term, c)
    return list(out.values())


def job_plan(r: Requirements, known: dict[str, Skill]) -> SearchPlan:
    # Places as phrases (vs exact values): "Austin" matches "Austin, TX". Years only score
    # (a band, like "senior"): a 4-year candidate for a 5+ job is shown, a little lower.
    plan = filter_plan(SearchFilters(certifications=r.certifications), known)
    return plan.model_copy(update={"places": exact(r.locations)})


def job_asked(
    r: Requirements, known: dict[str, Skill], title_skills: list[Skill], title_words: list[str]
) -> Asked:
    """What a job asks: required skills score fully, nice-to-haves are a bonus that is
    never missing (the user's rule, 2026-12-20), the title is judged against job titles."""
    required = job_concepts(r.skills, known)
    have = {c.skill or c.term for c in required}
    preferred = [c for c in job_concepts(r.nice_to_have, known) if (c.skill or c.term) not in have]
    asks_years = r.min_years is not None or r.max_years is not None
    return Asked(
        concepts=required,
        preferred=preferred,
        title_words=meaningful(title_words),
        title_categories=role_categories(title_skills, r.title),
        years_band=(r.min_years or 0.0, r.max_years) if asks_years else None,
        certifications=bool(r.certifications),
        requirements=bool(r.locations),
    )


def _paging(request: SearchRequest | MatchRequest) -> Paging:
    return Paging(request.limit, request.cursor, request.min_match)


def _log(event: str, started: float, page: SearchPage, skills: int, words: int) -> None:
    logger.info(
        event,
        extra={
            "results": len(page.items),
            "total": page.total,
            "skills": skills,
            "words": words,
            "latency_ms": round((time.perf_counter() - started) * 1000, 1),
        },
    )


class SearchService:
    def __init__(
        self,
        repo: SearchRepository,
        kb: KbService,
        embedder: Embedder,
        resumes: ResumeRepository,
        pool: int = SEMANTIC_POOL,
    ) -> None:
        self._repo = repo
        # A setting (vs the bare constant) so scripts.tune_pool can measure other sizes.
        self._pool = pool
        self._kb = kb
        self._embedder = embedder
        self._resumes = resumes

    async def keyword(self, request: SearchRequest) -> SearchPage:
        """One page of keyword results, with facet counts on the first page.

        Raises InputValidationError for a bad cursor or a min_match with nothing to score,
        UpstreamError if search is down."""
        started = time.perf_counter()
        skills, words = await self._kb.read_query(request.q) if request.q else ([], [])
        text, words, place = await self._bare_place(request.q or "", meaningful(words))
        f = request.filters
        known = await self._kb.lookup([*f.skills, *f.categories, *f.certifications])
        plan = query_plan(text, f, request.sort, skills, known).model_copy(
            update={"places": [place] if place else []}
        )
        roles = role_categories(skills, text)
        concepts = query_concepts(skills, roles) + filter_concepts(plan, known)
        asked = asked_of(plan, f, concepts, words, roles)
        page = await self._results(plan, asked, _paging(request), request.sort)
        _log("search.keyword", started, page, skills=len(skills), words=len(words))
        understood = QueryUnderstanding(
            skills=[s.id for s in skills], words=words, locations=plan.places
        )
        return page.model_copy(update={"understood": understood})

    async def nlp(self, request: SearchRequest) -> SearchPage:
        """Keyword search plus phrases read as filters or scoring, and meaning.

        Raises like `keyword`."""
        started = time.perf_counter()
        phrases = read_phrases(term_key(request.q or ""))
        text, place = await self._place(phrases.text)
        text, cert_terms, cert_ids = await self._certs(text)
        skills, words = await self._kb.read_query(text) if text else ([], [])
        words = meaningful(words)
        f = with_read_filters(request.filters, phrases, cert_terms)
        known = await self._kb.lookup([*f.skills, *f.categories, *f.certifications])
        plan = query_plan(text, f, request.sort, skills, known).model_copy(
            update={"places": [place] if place else []}
        )
        closeness = await self._closeness(meaning_text(phrases, skills, words), plan)
        roles = role_categories(skills, text)
        concepts = query_concepts(skills, roles) + filter_concepts(plan, known)
        asked = asked_of(plan, f, concepts, words, roles)
        asked = replace(
            asked,
            title_words=phrases.title_words,
            years_band=None if asked.asks_years() else phrases.band,
            closeness=closeness,
        )
        page = await self._results(plan, asked, _paging(request), request.sort)
        _log("search.nlp", started, page, skills=len(skills), words=len(words))
        understood = QueryUnderstanding(
            skills=[s.id for s in skills],
            words=words,
            min_years=f.min_years,
            max_years=f.max_years,
            locations=plan.places,
            certifications=cert_ids,
            seniority=phrases.seniority,
            meaning=closeness is not None,
        )
        return page.model_copy(update={"understood": understood})

    async def similar(self, resume_id: str, request: SimilarRequest) -> SearchPage:
        """Resumes like `resume_id`, best first; never the resume itself.

        Raises NotFoundError if there is no such resume, plus `keyword`'s errors."""
        started = time.perf_counter()
        source = await self._resumes.get_by_id(resume_id)
        if source is None:
            raise NotFoundError(f"No resume with id {resume_id}")
        f = request.filters
        known = await self._kb.lookup([*f.skills, *f.categories, *f.certifications])
        plan = filter_plan(f, known).model_copy(update={"exclude_ids": [resume_id]})
        asked = similar_asked(source, plan, known)
        if (vector := await self._resumes.get_embedding(resume_id)) is not None:
            closeness = await self._nearest(vector, plan, RESUME_SCALE, exclude=resume_id)
            asked = replace(asked, closeness=closeness)
        paging = Paging(request.limit, request.cursor, request.min_match)
        # No counts: a resume page shows a handful of similar people, not a results list.
        page = await self._results(plan, asked, paging, SortOrder.RELEVANCE, counts=False)
        _log("search.similar", started, page, skills=len(asked.concepts), words=0)
        understood = QueryUnderstanding(
            skills=[c.skill for c in asked.concepts if c.skill],
            words=asked.title_words,
            meaning=asked.closeness is not None,
        )
        return page.model_copy(update={"understood": understood})

    async def job(self, request: MatchRequest) -> SearchPage:
        """Resumes against a job's requirements, best match first.

        Raises like `keyword`."""
        started = time.perf_counter()
        r = request.requirements
        known, (title_skills, _) = await asyncio.gather(
            self._kb.lookup([*r.skills, *r.nice_to_have, *r.certifications]),
            self._kb.read_query(r.title or ""),
        )
        asked = job_asked(r, known, title_skills, term_key(r.title or "").split())
        plan = job_plan(r, known)
        names = [c.term for c in [*asked.concepts, *asked.preferred]]
        closeness = await self._closeness(" ".join([r.title or "", *names]).strip(), plan)
        asked = replace(asked, closeness=closeness)
        page = await self._results(plan, asked, _paging(request), SortOrder.RELEVANCE)
        _log("search.job", started, page, skills=len(names), words=len(asked.title_words))
        understood = QueryUnderstanding(
            skills=[c.skill for c in asked.concepts if c.skill],
            words=asked.title_words,
            min_years=r.min_years,
            max_years=r.max_years,
            locations=plan.places,
            certifications=plan.cert_skills,
            meaning=closeness is not None,
        )
        return page.model_copy(update={"understood": understood})

    async def _place(self, text: str) -> tuple[str, str | None]:
        """A place after "in" / "near" that some resume's location really contains
        ("in fintech" is not a place, so it stays a word)."""
        candidates = place_candidates(text)
        place = await self._repo.known_place(candidates) if candidates else None
        return (without_place(text, place), place) if place else (text, None)

    async def _bare_place(self, q: str, words: list[str]) -> tuple[str, list[str], str | None]:
        """A place among a keyword search's words, with no "in" before it ("python austin
        tx"): the longest run of them that some resume's location contains. It becomes the
        location filter, as in NLP search: locations aren't in the searched text, so as words
        they found only the few who mention the city. Known skills are never places.
        Returns (query, words, place) with the place's words taken out."""
        candidates = place_runs(words)
        place = await self._repo.known_place(candidates) if candidates else None
        if place is None:
            return q, words, None
        gone = set(place.split())
        return without_words(term_key(q), place), [w for w in words if w not in gone], place

    async def _certs(self, text: str) -> tuple[str, list[str], list[str]]:
        """(text without "certified", the certified skills' terms, their KB ids)."""
        spans = cert_spans(text)
        if not spans:
            return text, [], []
        grams = [g for s in spans for g in ngram_keys(f"{s.before} {s.after}")]
        known = await self._kb.lookup(grams)
        terms = [t for s in spans if (t := cert_subject(s, set(known)))]
        return without_cert_markers(text), terms, [known[t].id for t in terms]

    async def _closeness(self, text: str, plan: SearchPlan) -> dict[str, float] | None:
        if not text:
            return None
        vector = await self._embedder.embed_query(text)
        return await self._nearest(vector, plan, QUERY_SCALE)

    async def _nearest(
        self, vector: list[float], plan: SearchPlan, scale: MeaningScale, exclude: str = ""
    ) -> dict[str, float]:
        # One more than the pool when the source resume itself will be among the nearest.
        nearest = await self._repo.closest(vector, plan, self._pool + bool(exclude))
        return closeness_of([n for n in nearest if n[0] != exclude], scale, self._pool)

    async def _results(
        self,
        plan: SearchPlan,
        asked: Asked,
        paging: Paging,
        sort: SortOrder,
        counts: bool = True,
    ) -> SearchPage:
        clauses = score_clauses(asked)
        check_min_match(paging.min_match, sort, clauses)
        plan = plan.model_copy(update={"scoring": clauses})
        (items, next_cursor), (total, facets) = await asyncio.gather(
            self._page(plan, asked, paging),
            self._counts(plan, first_page=counts and paging.cursor is None),
        )
        return SearchPage(
            items=items,
            next_cursor=next_cursor,
            total=total,
            facets=facets,
            understood=QueryUnderstanding(),
        )

    async def _page(
        self, plan: SearchPlan, asked: Asked, paging: Paging
    ) -> tuple[list[SearchHit], str | None]:
        rows = await self._repo.search(plan, paging.limit + 1, paging.cursor)
        # One extra row tells us whether there is a next page, without counting.
        page, has_more = rows[: paging.limit], len(rows) > paging.limit
        hits = await self._repo.text_hits([r.id for r in page], text_tests(plan.scoring))
        page = [with_highlights(r, hits.get(r.id)) for r in page]
        matches = [explain(asked, plan.scoring, r, keys_of(hits.get(r.id))) for r in page]
        if drift := sum(drifted(r, m) for r, m in zip(page, matches, strict=True)):
            logger.warning("search.score_drift", extra={"results": drift})
        cards = [card(r, m) for r, m in zip(page, matches, strict=True)]
        return at_least(cards, paging.min_match, page[-1].token if has_more else None)

    async def _counts(self, plan: SearchPlan, first_page: bool) -> tuple[int | None, Facets | None]:
        # Counts only on the first page: they don't change while paging, and each costs
        # a second search.
        if not first_page:
            return None, None
        return await self._repo.facets(plan)
