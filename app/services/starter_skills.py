"""A small built-in skill vocabulary, used until the knowledge base (Phase 5) replaces it.

Shared by the offline heuristic extractor and the synthetic data generator so both
speak the same skill ids.
"""

import re

# skill id -> categories
SKILLS: dict[str, list[str]] = {
    "aws": ["cloud"], "gcp": ["cloud"], "azure": ["cloud"], "python": ["programming"],
    "java": ["programming"], "go": ["programming"], "typescript": ["programming", "frontend"],
    "react": ["frontend"], "fastapi": ["backend"], "spring": ["backend"], "docker": ["devops"],
    "kubernetes": ["devops", "cloud"], "terraform": ["devops", "cloud"], "postgresql": ["database"],
    "mongodb": ["database"], "spark": ["data"], "airflow": ["data"], "pytorch": ["ml"],
}  # fmt: skip

# alias (lower case) -> skill id
ALIASES: dict[str, str] = {
    "amazon web services": "aws", "google cloud": "gcp", "golang": "go", "k8s": "kubernetes",
    "postgres": "postgresql", "react.js": "react", "reactjs": "react", "torch": "pytorch",
    "apache spark": "spark", "apache airflow": "airflow", "ts": "typescript",
}  # fmt: skip

_TERMS = sorted({*SKILLS, *ALIASES}, key=len, reverse=True)  # longest first: "apache spark"
_PATTERN = re.compile(r"(?<![\w.])(" + "|".join(map(re.escape, _TERMS)) + r")(?![\w])", re.I)


def find_skills(text: str) -> list[str]:
    """Skill ids mentioned in `text`, in first-seen order."""
    found: dict[str, None] = {}
    for match in _PATTERN.finditer(text):
        term = match.group(1).lower()
        found[ALIASES.get(term, term)] = None
    return list(found)


def normalize_skills(names: list[str]) -> list[str]:
    """Lower-case, map aliases to skill ids ("k8s" -> "kubernetes"), drop blanks/repeats."""
    cleaned = (n.strip().lower() for n in names if n and n.strip())
    return list(dict.fromkeys(ALIASES.get(n, n) for n in cleaned))


def categories_for(skills: list[str]) -> list[str]:
    return sorted({c for s in skills for c in SKILLS.get(s, [])})
