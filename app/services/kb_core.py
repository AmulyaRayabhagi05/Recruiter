"""The curated core of the knowledge base (app/kb/tech_core.toml), in memory.

Used where the database KB isn't available or isn't wanted: the offline heuristic
extractor (finding known skills in free text) and the synthetic data generator.
The same file seeds the database KB, so ids agree everywhere.
"""

import re
import tomllib
from functools import cache
from pathlib import Path
from typing import Any

from app.models.skill import Skill, SkillKind
from app.services.kb_graph import term_key
from app.services.kb_import import build_kb

CORE_FILE = Path(__file__).resolve().parents[1] / "kb" / "tech_core.toml"


@cache
def load_core() -> dict[str, Any]:
    with CORE_FILE.open("rb") as f:
        return tomllib.load(f)


@cache
def core_skills() -> dict[str, Skill]:
    return {s.id: s for s in build_kb(load_core()).skills}


@cache
def _pattern() -> tuple[re.Pattern[str], dict[str, str]]:
    terms: dict[str, str] = {}
    for skill in core_skills().values():
        if skill.kind is SkillKind.SKILL:
            for key in (term_key(skill.name), *skill.aliases):
                if len(key) > 1:  # "c" / "r" in free text are almost never the language
                    terms.setdefault(key, skill.id)
    ordered = sorted(terms, key=len, reverse=True)  # longest first: "apache spark"
    regex = r"(?<![\w.+#])(" + "|".join(map(re.escape, ordered)) + r")(?![\w+#])"
    return re.compile(regex), terms


def find_skills(text: str) -> list[str]:
    """Core skill ids mentioned in free text, in first-seen order."""
    # Match on the normalised text so "CI/CD" meets the key "ci cd".
    pattern, terms = _pattern()
    found = (terms[m.group(1)] for m in pattern.finditer(term_key(text)))
    return list(dict.fromkeys(found))


def tags_for(skill_ids: list[str]) -> tuple[list[str], list[str]]:
    """(ancestors, categories) of core skills, for resumes built without the database."""
    skills = [core_skills()[i] for i in skill_ids if i in core_skills()]
    ancestors = {a: None for s in skills for a in s.ancestors if a not in skill_ids}
    categories = {c: None for s in skills for c in s.categories}
    return list(ancestors), sorted(categories)
