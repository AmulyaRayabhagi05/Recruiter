"""The knowledge base at work: tags resumes at ingest, grows from unknown terms, and
re-tags resumes when it changes.

Tagging stores, on each resume:
- `skills`: canonical ids of skills it states (and those its projects/certifications show),
- `skill_ancestors`: what those imply (AWS -> cloud). Kept separate so search can match
  them but rank them below direct matches (the user's choice),
- `skill_categories`: recruiter categories, for browsing and facets,
- `unmapped_skills`: terms the KB doesn't know yet; also counted in `kb_candidates`.
"""

import logging
from collections import Counter
from collections.abc import Iterable
from itertools import batched, chain

from app.core.errors import ConflictError, InputValidationError, NotFoundError
from app.core.limits import (
    KB_AUTO_ACCEPT_CONFIDENCE,
    KB_MIN_CANDIDATE_COUNT,
    KB_PROPOSE_BATCH,
    MAX_TERM_LEN,
    MAX_TERM_WORDS,
)
from app.interfaces.resume_repository import ResumeRepository
from app.interfaces.skill_proposer import SkillProposer
from app.interfaces.skill_repository import KbCandidateRepository, SkillRepository
from app.models.resume import (
    Certification,
    NewResume,
    ResumeTags,
    evidence_text,
    title_levels,
)
from app.models.skill import (
    AcceptCandidate,
    CandidateStatus,
    KbCandidate,
    Proposal,
    Skill,
    SkillKind,
    SkillSource,
)
from app.services.kb_core import core_skills
from app.services.kb_graph import ngram_keys, slugify, term_key

logger = logging.getLogger(__name__)


def usable_term(raw: str) -> str | None:
    """The term key, or None for blanks and sentence-like junk."""
    key = term_key(raw)
    if not key or len(key) > MAX_TERM_LEN or len(key.split()) > MAX_TERM_WORDS:
        return None
    return key


def unique(items: Iterable[str]) -> list[str]:
    return list(dict.fromkeys(items))


def usable_terms(raws: Iterable[str]) -> list[str]:
    return [k for raw in raws if (k := usable_term(raw))]


def ids_of(keys: list[str], found: dict[str, Skill]) -> list[str]:
    return unique(found[k].id for k in keys if k in found)


def tag_certifications(
    certs: list[Certification], grams: list[list[str]], found: dict[str, Skill]
) -> list[str]:
    """Set each certification's skills from the known phrases in its name; returns them."""
    all_hits: list[str] = []
    for cert, cert_grams in zip(certs, grams, strict=True):
        # Only real skills: "AWS Certified Data Engineer" is about AWS, not the category
        # "data" (a category is only taken when a resume lists it as a skill).
        known = [g for g in cert_grams if g in found and found[g].kind is SkillKind.SKILL]
        hits = _drop_contained(known)
        cert.skills = ids_of(hits, found)
        all_hits += hits
    return all_hits


def retagged(
    row: ResumeTags,
    by_id: dict[str, Skill],
    by_term: dict[str, Skill],
    title_categories: dict[str, set[str]],
) -> ResumeTags:
    """One resume's tags recomputed against the current KB."""
    skills = [by_id[i] for i in row.skills if i in by_id]
    skills += [by_term[t] for t in row.unmapped_skills if t in by_term]
    ids, ancestors, categories = tags_from(skills)
    ids += [i for i in row.skills if i not in by_id]  # keep ids the KB lost track of
    shown, shown_ancestors, strength = evidence(skills, row.evidence)
    return ResumeTags(
        id=row.id,
        skills=ids,
        skill_ancestors=ancestors,
        skill_categories=categories,
        unmapped_skills=[t for t in row.unmapped_skills if t not in by_term],
        evidenced_skills=shown,
        evidenced_ancestors=shown_ancestors,
        category_strength=strength,
        titles=title_levels(row.jobs, title_categories),
    )


def skill_terms(skill: Skill) -> list[str]:
    # Single letters ("c", "r") would match stray letters in prose; they need a listing.
    return [k for k in unique(map(term_key, [skill.name, *skill.aliases])) if len(k) > 1]


def evidence(
    skills: list[Skill], text: str, always: Iterable[Skill] = ()
) -> tuple[list[str], list[str], dict[str, int]]:
    """(skills the work text shows, what they imply, evidenced skills per category).

    A skill is evidenced when its name or an alias appears as a phrase in the experience
    or projects text. Trade-off: short common words can give false evidence ("go"), as
    in any ATS keyword scan."""
    padded = f" {term_key(text)} "
    given = {s.id for s in always}
    shown = [s for s in skills if s.id in given or any(f" {k} " in padded for k in skill_terms(s))]
    ids, ancestors, _ = tags_from(shown)
    strength = Counter(c for s in shown for c in s.categories)
    return ids, ancestors, dict(sorted(strength.items()))


def tags_from(skills: list[Skill]) -> tuple[list[str], list[str], list[str]]:
    """(skill ids, ancestors not already direct, categories) for these skills."""
    ids = unique(s.id for s in skills)
    ancestors = {a: None for s in skills for a in s.ancestors if a not in ids}
    categories = sorted({c for s in skills for c in s.categories})
    return ids, list(ancestors), categories


def parent_choices() -> dict[str, str]:
    """What the LLM may attach new terms to: the curated categories and core skills."""
    return {s.id: s.name for s in core_skills().values()}


def split_known(
    listed: list[str], cert_hits: list[str], found: dict[str, Skill]
) -> tuple[list[str], list[Skill]]:
    """Listed terms the KB doesn't know, and the skills for every term it does."""
    unmapped = unique(k for k in listed if k not in found)
    return unmapped, [found[k] for k in [*listed, *cert_hits] if k in found]


def categories_named(grams: dict[str, list[str]], found: dict[str, Skill]) -> dict[str, set[str]]:
    """Categories of the known skills among each text's word groups (`grams`)."""
    return {
        t: {c for g in gs if g in found for c in found[g].categories} for t, gs in grams.items()
    }


def set_evidence(resume: NewResume, direct: list[Skill], shown: list[Skill]) -> None:
    """Fill the resume's evidence fields from its jobs, experience and projects."""
    text = evidence_text((j.title for j in resume.jobs), resume.sections, resume.projects)
    resume.evidenced_skills, resume.evidenced_ancestors, resume.category_strength = evidence(
        direct, text, always=shown
    )


class KbService:
    def __init__(
        self,
        skills: SkillRepository,
        candidates: KbCandidateRepository,
        resumes: ResumeRepository,
    ) -> None:
        self._skills = skills
        self._candidates = candidates
        self._resumes = resumes

    # --- ingest ---

    async def tag(self, resume: NewResume) -> NewResume:
        """Map the resume's skill terms to KB ids and fill the tag fields. Unknown terms
        are kept on the resume and counted as candidates for the KB."""
        stated = usable_terms(resume.skills)
        from_projects = usable_terms(s for p in resume.projects for s in p.skills)
        cert_grams = [ngram_keys(f"{c.name} {c.issuer or ''}") for c in resume.certifications]
        lookup = unique([*stated, *from_projects, *chain.from_iterable(cert_grams)])
        found = await self._current(await self._skills.find_by_terms(lookup))

        for project in resume.projects:
            project.skills = ids_of(usable_terms(project.skills), found)
        cert_hits = tag_certifications(resume.certifications, cert_grams, found)

        unmapped, direct = split_known([*stated, *from_projects], cert_hits, found)
        resume.skills, resume.skill_ancestors, resume.skill_categories = tags_from(direct)
        resume.unmapped_skills = unmapped
        # Project skills are evidence too: they come from the projects section.
        set_evidence(resume, direct, [found[k] for k in from_projects if k in found])
        titles = await self.categories_in([j.title for j in resume.jobs])
        resume.titles = title_levels(resume.jobs, titles)
        await self._candidates.record(unmapped)
        logger.info("kb.tagged", extra={"skills": len(resume.skills), "unmapped": len(unmapped)})
        return resume

    async def _current(self, found: dict[str, Skill]) -> dict[str, Skill]:
        """Swap deprecated skills for their replacements (one extra lookup at most)."""
        replaced = [s.replaced_by for s in found.values() if s.deprecated and s.replaced_by]
        if not replaced:
            return found
        replacements = await self._skills.get_many(replaced)
        return {
            k: replacements.get(s.replaced_by or "", s) if s.deprecated else s
            for k, s in found.items()
        }

    # --- lookups ---

    async def resolve(self, term: str) -> Skill:
        key = term_key(term)
        found = await self._current(await self._skills.find_by_terms([key]))
        if key not in found:
            raise NotFoundError(f"No skill known as {term!r}")
        return found[key]

    async def lookup(self, terms: list[str]) -> dict[str, Skill]:
        """Current skill for each term the KB knows, keyed by term key (one query)."""
        return await self._current(await self._skills.find_by_terms(unique(map(term_key, terms))))

    async def read_query(self, text: str) -> tuple[list[Skill], list[str]]:
        """Known skills in free text (longest phrase wins, in order) and the leftover words.

        "senior aws data engineer" -> ([aws, data], ["senior", "engineer"])."""
        key = term_key(text)
        grams = ngram_keys(key)
        found = await self._current(await self._skills.find_by_terms(grams))
        hits = _drop_contained([g for g in grams if g in found])
        hits.sort(key=lambda g: f" {key} ".find(f" {g} "))
        covered = {w for g in hits for w in g.split()}
        skills = list({found[g].id: found[g] for g in hits}.values())
        return skills, unique(w for w in key.split() if w not in covered)

    async def categories_in(self, texts: list[str]) -> dict[str, set[str]]:
        """Recruiter categories each text points at, in one lookup: "Cyber Security
        Analyst" -> {security}. Used to judge whether a job title fits a category."""
        grams = {t: ngram_keys(t) for t in unique(texts)}
        found = await self._current(
            await self._skills.find_by_terms(unique(chain.from_iterable(grams.values())))
        )
        return categories_named(grams, found)

    async def get_skill(self, skill_id: str) -> Skill:
        skill = (await self._skills.get_many([skill_id])).get(skill_id)
        if skill is None:
            raise NotFoundError(f"No skill with id {skill_id}")
        return skill

    async def list_candidates(self, status: CandidateStatus, limit: int) -> list[KbCandidate]:
        return await self._candidates.list(status, limit)

    # --- growing the KB ---

    async def accept(
        self,
        term: str,
        decision: AcceptCandidate,
        source: SkillSource = SkillSource.REVIEWED,
    ) -> Skill:
        """Turn a candidate into a skill (or an alias of an existing one), then re-tag
        the resumes that had it. Raises NotFoundError, ConflictError (already decided),
        InputValidationError (no parents, or unknown parents)."""
        candidate = await self._open_candidate(term)
        proposal = candidate.proposal or Proposal(is_skill=True)
        name = decision.name or proposal.name or term
        same = (await self._skills.find_by_terms([term_key(name)])).get(term_key(name))
        if same is not None:
            # The proposal names a skill we have: the term is just another name for it.
            await self._skills.add_alias(same.id, term)
            skill = same
        else:
            parents = decision.parents or proposal.parents
            aliases = decision.aliases if decision.aliases is not None else proposal.aliases
            skill = await self._create(name, term, parents, aliases, source)
        await self._skills.save_synonyms([skill])
        await self._candidates.decide(term, CandidateStatus.ACCEPTED, skill.id)
        retagged = await self.retag(unmapped=[term])
        logger.info(
            "kb.accepted", extra={"skill": skill.id, "source": source.value, "retagged": retagged}
        )
        return skill

    async def reject(self, term: str) -> KbCandidate:
        await self._open_candidate(term)
        await self._candidates.decide(term, CandidateStatus.REJECTED)
        rejected = await self._candidates.get(term)
        assert rejected is not None  # noqa: S101  (just read above)
        return rejected

    async def _open_candidate(self, term: str) -> KbCandidate:
        candidate = await self._candidates.get(term)
        if candidate is None:
            raise NotFoundError(f"No candidate term {term!r}")
        if candidate.status in (CandidateStatus.ACCEPTED, CandidateStatus.REJECTED):
            raise ConflictError(f"{term!r} was already {candidate.status.value}")
        return candidate

    async def _create(
        self, name: str, term: str, parents: list[str], aliases: list[str], source: SkillSource
    ) -> Skill:
        lineage = await self._parents(parents)
        keys = [k for k in usable_terms([term, *aliases]) if k != term_key(name)]
        taken = await self._skills.find_by_terms(keys)
        # A new leaf can't create a cycle, so its lineage is its parents' plus theirs.
        skill = Skill(
            id=await self._free_id(slugify(name)),
            name=name,
            aliases=[k for k in unique(keys) if k not in taken],
            parents=parents,
            ancestors=unique([*parents, *chain.from_iterable(s.ancestors for s in lineage)]),
            categories=sorted(set(chain.from_iterable(s.categories for s in lineage))),
            source=source,
        )
        await self._skills.insert(skill)
        return skill

    async def _parents(self, parents: list[str]) -> list[Skill]:
        """The parent skills, in order. Raises InputValidationError if none or unknown."""
        if not parents:
            raise InputValidationError("Choose at least one parent for the new skill")
        known = await self._skills.get_many(parents)
        unknown = [p for p in parents if p not in known]
        if unknown:
            raise InputValidationError(f"Unknown parent ids: {unknown}")
        return [known[p] for p in parents]

    async def _free_id(self, wanted: str) -> str:
        options = [wanted, *(f"{wanted}-{n}" for n in range(2, 10))]
        taken = await self._skills.get_many(options)
        return next(o for o in options if o not in taken)

    async def propose(self, proposer: SkillProposer, limit: int) -> Counter[str]:
        """Ask the LLM about the most-seen new terms. Confident proposals are accepted
        (marked auto), confident "not a skill" answers rejected, the rest queued for a person."""
        outcome: Counter[str] = Counter()
        choices = parent_choices()
        new = await self._candidates.list(CandidateStatus.NEW, limit, KB_MIN_CANDIDATE_COUNT)
        for batch in batched(new, KB_PROPOSE_BATCH):
            proposals = await proposer.propose([c.term for c in batch], choices)
            for term, proposal in proposals.items():
                outcome[await self._apply(term, proposal, choices)] += 1
        logger.info("kb.proposed", extra=dict(outcome))
        return outcome

    async def _apply(self, term: str, proposal: Proposal, choices: dict[str, str]) -> str:
        sure = proposal.confidence >= KB_AUTO_ACCEPT_CONFIDENCE
        if sure and not proposal.is_skill:
            await self._candidates.decide(term, CandidateStatus.REJECTED)
            return "rejected"
        await self._candidates.set_proposal(term, proposal)
        valid = proposal.is_skill and proposal.parents and set(proposal.parents) <= set(choices)
        if sure and valid:
            await self.accept(term, AcceptCandidate(), SkillSource.AUTO)
            return "auto_accepted"
        return "pending"

    async def retag(
        self, skill_ids: list[str] | None = None, unmapped: list[str] | None = None
    ) -> int:
        """Recompute KB fields of affected resumes (all of them when both are None)."""
        rows = await self._resumes.list_tags(skill_ids, unmapped)
        if not rows:
            return 0
        by_id = await self._skills.get_many(unique(i for r in rows for i in r.skills))
        terms = unique(t for r in rows for t in r.unmapped_skills)
        by_term = await self._current(await self._skills.find_by_terms(terms))
        titles = await self.categories_in([j.title for r in rows for j in r.jobs])
        updates = [retagged(row, by_id, by_term, titles) for row in rows]
        await self._resumes.set_tags(updates)
        return len(updates)


def _drop_contained(matches: list[str]) -> list[str]:
    """Keep the longest matches: in "Microsoft Azure Administrator", "microsoft azure"
    wins over a separate "azure" match inside it."""
    return [g for g in matches if not any(h != g and f" {g} " in f" {h} " for h in matches)]
