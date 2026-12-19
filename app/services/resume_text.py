"""The text that represents a resume for semantic search (what gets embedded)."""

from app.models.resume import NewResume

# bge-small reads at most 512 tokens (~2,000 characters); anything after is ignored
# by the model, so cut it ourselves and keep the most telling parts first.
MAX_EMBED_CHARS = 2000


def embedding_text(r: NewResume) -> str:
    """Headline, summary, skills, roles, projects and certifications, most important first.

    Contact details are deliberately absent: they carry no meaning for matching, and
    vectors shouldn't encode personal data.
    """
    parts = [
        r.headline or "",
        r.summary or "",
        "Skills: " + ", ".join(r.skills) if r.skills else "",
        "; ".join(f"{j.title} at {j.company}" for j in r.jobs),
        "; ".join(f"{c.name}" for c in r.certifications),
        "; ".join(f"{p.name}: {p.description or ''}".strip() for p in r.projects),
    ]
    return "\n".join(p for p in parts if p)[:MAX_EMBED_CHARS]
