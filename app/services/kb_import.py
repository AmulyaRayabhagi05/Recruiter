"""Builds the knowledge base from the curated core and O*NET, deterministically.

Merge rule: two entries are the same skill when any of their term keys match
("Amazon Web Services AWS software" from O*NET has the alias "amazon web services aws",
which the curated `aws` owns, so it merges into `aws`). The curated core is added first
and wins every clash, so recruiter-facing ids and categories stay stable whatever an
import brings. A term can belong to one skill only; a clash is kept out and reported.
"""

import csv
import io
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

from app.models.skill import Skill, SkillKind, SkillSource
from app.services.kb_graph import compute_ancestors, slugify, term_key

ONET_SOFTWARE_PREFIX = "2.E."


@dataclass
class _Entry:
    id: str
    name: str
    kind: SkillKind
    source: SkillSource
    domain: str
    parents: list[str] = field(default_factory=list)
    aliases: list[str] = field(default_factory=list)


@dataclass
class KbBuild:
    skills: list[Skill]
    conflicts: list[str]


@dataclass
class OnetTool:
    name: str
    element_id: str


class KbBuilder:
    def __init__(self, domain: str) -> None:
        self.domain = domain
        self.entries: dict[str, _Entry] = {}
        self.owner: dict[str, str] = {}  # term key -> skill id
        self.conflicts: list[str] = []

    def add(
        self,
        name: str,
        kind: SkillKind,
        source: SkillSource,
        parents: Iterable[str] = (),
        aliases: Iterable[str] = (),
        skill_id: str | None = None,
    ) -> str:
        """Add an entry, or merge it into the existing one sharing any term. Returns its id."""
        keys = [term_key(name), *(term_key(a) for a in aliases)]
        existing = next((self.owner[k] for k in keys if k in self.owner), None)
        if existing is not None and self._clashes(existing, kind, name):
            return existing
        if existing is None:
            existing = self._new_id(skill_id or slugify(name))
            self.entries[existing] = _Entry(existing, name, kind, source, self.domain)
            # The id is a term too, so code that emits ids ("cplusplus") resolves the same way.
            keys.append(term_key(existing))
        self._link(self.entries[existing], parents, source)
        for key in keys:
            self._claim(existing, key)
        return existing

    def _clashes(self, existing: str, kind: SkillKind, name: str) -> bool:
        # Only like merges with like: an O*NET tool literally named "Database" must not
        # become (and give parents to) the `database` category.
        if self.entries[existing].kind is kind:
            return False
        self.conflicts.append(f"{kind.value} {name!r} skipped: its name belongs to {existing}")
        return True

    @staticmethod
    def _link(entry: _Entry, parents: Iterable[str], source: SkillSource) -> None:
        # The curated hierarchy is deliberate; imports may add names to a curated skill
        # but not parents (O*NET files AWS under "database query software").
        if entry.source is SkillSource.CURATED and source is not SkillSource.CURATED:
            return
        entry.parents += [p for p in parents if p != entry.id and p not in entry.parents]

    def _new_id(self, wanted: str) -> str:
        candidate, n = wanted, 2
        while candidate in self.entries:
            candidate, n = f"{wanted}-{n}", n + 1
        return candidate

    def _claim(self, skill_id: str, key: str) -> None:
        if not key:
            return
        owner = self.owner.setdefault(key, skill_id)
        if owner != skill_id:
            self.conflicts.append(f"term {key!r}: kept on {owner}, not added to {skill_id}")
            return
        entry = self.entries[skill_id]
        if key != term_key(entry.name) and key not in entry.aliases:
            entry.aliases.append(key)

    def finish(self) -> KbBuild:
        """Compute ancestors and categories. Raises InputValidationError on a cycle."""
        ancestors = compute_ancestors({i: e.parents for i, e in self.entries.items()})
        skills = []
        for entry in self.entries.values():
            lineage = [entry.id, *ancestors[entry.id]]
            skills.append(
                Skill(
                    id=entry.id,
                    name=entry.name,
                    kind=entry.kind,
                    domain=entry.domain,
                    aliases=entry.aliases,
                    parents=entry.parents,
                    ancestors=ancestors[entry.id],
                    categories=[i for i in lineage if self.entries[i].kind is SkillKind.CATEGORY],
                    source=entry.source,
                )
            )
        return KbBuild(skills=skills, conflicts=self.conflicts)


def add_core(builder: KbBuilder, core: dict[str, Any]) -> None:
    """Categories first (so they own their names), then skills in file order."""
    for cat_id, name in core["categories"].items():
        spaced = cat_id.replace("-", " ")
        builder.add(name, SkillKind.CATEGORY, SkillSource.CURATED, (), [spaced], skill_id=cat_id)
    for skill_id, spec in core["skills"].items():
        builder.add(
            spec["name"],
            SkillKind.SKILL,
            SkillSource.CURATED,
            spec.get("parents", []),
            spec.get("aliases", []),
            skill_id=skill_id,
        )


def add_onet(
    builder: KbBuilder, core: dict[str, Any], groups: dict[str, str], tools: list[OnetTool]
) -> None:
    """O*NET software: group -> software type -> tool, with the core's mappings on top.

    `groups` maps element ids (2.E.N and 2.E.N.x) to names. Only element ids the tools
    use become nodes, so unused O*NET entries don't clutter the KB.
    """
    onet = core.get("onet", {})
    excluded = set(onet.get("exclude_categories", []))
    category_parents: dict[str, list[str]] = onet.get("category_parents", {})
    prefixes: dict[str, str] = onet.get("name_prefix_parents", {})
    node_ids: dict[str, str] = {}
    for element_id in sorted({t.element_id for t in tools} - excluded):
        group_id = element_id.rsplit(".", 1)[0]
        group = builder.add(groups[group_id], SkillKind.GROUP, SkillSource.ONET)
        parents = [group, *category_parents.get(element_id, [])]
        node_ids[element_id] = builder.add(
            groups[element_id], SkillKind.GROUP, SkillSource.ONET, parents
        )
    for tool in sorted(tools, key=lambda t: (t.name, t.element_id)):
        if tool.element_id in excluded:
            continue
        parents = [node_ids[tool.element_id]]
        parents += [p for prefix, p in prefixes.items() if tool.name.startswith(prefix)]
        aliases = [tool.name.removesuffix(" software")] if tool.name.endswith(" software") else []
        builder.add(tool.name, SkillKind.SKILL, SkillSource.ONET, parents, aliases)


def parse_onet(software_csv: str, reference_csv: str) -> tuple[dict[str, str], list[OnetTool]]:
    """O*NET's software_skills.csv and content_model_reference.csv -> (element names, tools).

    A tool listed for many occupations appears once per software type.
    """
    groups = {
        row["Element ID"]: row["Element Name"]
        for row in csv.DictReader(io.StringIO(reference_csv))
        if row["Element ID"].startswith(ONET_SOFTWARE_PREFIX)
    }
    pairs = {
        (row["Workplace Example"].strip(), row["Element ID"])
        for row in csv.DictReader(io.StringIO(software_csv))
        if row["Workplace Example"].strip()
    }
    return groups, [OnetTool(name, element_id) for name, element_id in sorted(pairs)]


def build_kb(
    core: dict[str, Any],
    groups: dict[str, str] | None = None,
    tools: list[OnetTool] | None = None,
    learned: list[Skill] | None = None,
) -> KbBuild:
    """Core first, then skills learned from resumes (so an import never loses them),
    then O*NET. Raises InputValidationError on a cycle or an unknown parent."""
    builder = KbBuilder(core["domain"])
    add_core(builder, core)
    for skill in learned or []:
        builder.add(skill.name, skill.kind, skill.source, skill.parents, skill.aliases, skill.id)
    if tools:
        add_onet(builder, core, groups or {}, tools)
    return builder.finish()
