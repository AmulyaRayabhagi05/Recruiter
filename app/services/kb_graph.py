"""Pure knowledge-base helpers: term normalisation, ids, and ancestor precomputation.

No I/O here, so the rules that every lookup depends on are tested in isolation.
"""

import re
from collections import deque
from functools import lru_cache

from app.core.errors import InputValidationError

_NOT_TERM = re.compile(r"[^a-z0-9+#.]+")


# Cached: scoring a ranking window normalises the same titles and hit words hundreds of
# times per search. Pure and bounded, so a stale or unbounded cache can't happen.
@lru_cache(maxsize=8192)
def term_key(text: str) -> str:
    """The form every term is matched in: lower case, punctuation (except + # .) as
    spaces, single spaces. "React.JS," -> "react.js", "C++" -> "c++", "Node  JS" -> "node js"."""
    # Only trailing dots go ("aws." -> "aws"); a leading one is meaningful (".net").
    words = (w.rstrip(".") for w in _NOT_TERM.sub(" ", text.lower()).split())
    return " ".join(w for w in words if w)


def slugify(name: str) -> str:
    """A url-safe id from a name: "C++" -> "cplusplus", "Amazon Redshift" -> "amazon-redshift"."""
    text = name.lower().replace("+", "plus").replace("#", "sharp")
    return re.sub(r"[^a-z0-9]+", "-", text).strip("-") or "skill"


def compute_ancestors(parents: dict[str, list[str]]) -> dict[str, list[str]]:
    """All ancestors of every node, nearest first (breadth-first).

    Raises InputValidationError for an unknown parent id or a cycle (a skill can't be
    its own ancestor), naming the nodes involved so the data can be fixed.
    """
    for node, ps in parents.items():
        unknown = [p for p in ps if p not in parents]
        if unknown:
            raise InputValidationError(f"{node}: unknown parent(s) {unknown}")
    result: dict[str, list[str]] = {}
    for node in parents:
        seen: dict[str, None] = {}
        queue = deque(parents[node])
        while queue:
            current = queue.popleft()
            if current == node:
                raise InputValidationError(f"cycle: {node} is its own ancestor")
            if current not in seen:
                seen[current] = None
                queue.extend(parents[current])
        result[node] = list(seen)
    return result


def ngram_keys(text: str, max_words: int = 4) -> list[str]:
    """Every run of 1..max_words words in `text` (as term keys), for finding known skills
    inside a short phrase like a certification name. Single characters are skipped:
    "C" or "R" inside a phrase is almost never the language."""
    words = term_key(text).split()
    grams = {
        " ".join(words[i : i + n])
        for n in range(1, max_words + 1)
        for i in range(len(words) - n + 1)
    }
    return sorted(g for g in grams if len(g) > 1)
