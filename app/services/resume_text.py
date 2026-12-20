"""The text that represents a resume for semantic search (what gets embedded)."""

from app.models.resume import NewResume, ResumeSections

# bge-small reads at most 512 tokens (~2,000 characters); anything after is ignored
# by the model, so cut it ourselves and keep the most telling parts first.
MAX_EMBED_CHARS = 2000
# Bump when embedding_text changes: stored vectors are tagged with it, so the backfill
# (scripts.embed_resumes) re-makes every vector built from the old recipe.
# v2 (2026-12-20): the work (experience bullets) instead of the skills list.
EMBEDDING_TEXT_VERSION = 2


def vector_tag(model: str) -> str:
    """What a stored vector is labelled with: the model and the text recipe it came from."""
    return f"{model}#text-v{EMBEDDING_TEXT_VERSION}"


def embedding_text(r: NewResume) -> str:
    """Headline, summary, then the work: experience bullets and projects, then certificates.

    The user's rule (2026-12-20): what someone did decides fit, so meaning is read from the
    work, not from the skills list (a skill only listed earns nothing in the match % either).
    Contact details are deliberately absent: they carry no meaning for matching, and
    vectors shouldn't encode personal data.
    """
    sections = r.sections or ResumeSections()
    # Without section text (older resumes), the parsed jobs and projects stand in.
    parts = [
        r.headline,
        r.summary,
        sections.experience or "; ".join(f"{j.title} at {j.company}" for j in r.jobs),
        sections.projects
        or "; ".join(f"{p.name}: {p.description or ''}".strip() for p in r.projects),
        "; ".join(c.name for c in r.certifications),
    ]
    return "\n".join(p for p in parts if p)[:MAX_EMBED_CHARS]
