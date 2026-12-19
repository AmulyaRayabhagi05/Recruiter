"""Backward-compatibility rules for the public API contract (OpenAPI).

Within /api/v1 changes must be additive. Breaking:
  - a path or method disappears
  - a response/request schema loses a property, or a property changes type
  - an enum loses a value
  - a property becomes required that was optional (or is new and required)
New paths, new optional properties and new enum values are fine.

Deliberately small: it checks the things that break real clients, not every
OpenAPI nuance. Swap for a full diff tool (e.g. oasdiff) if the API grows a lot.
"""

from typing import Any

Spec = dict[str, Any]


def find_breaking_changes(old: Spec, new: Spec) -> list[str]:
    return _paths(old, new) + _schemas(old, new)


def _paths(old: Spec, new: Spec) -> list[str]:
    problems: list[str] = []
    new_paths = new.get("paths", {})
    for path, methods in old.get("paths", {}).items():
        if path not in new_paths:
            problems.append(f"path removed: {path}")
            continue
        problems += [
            f"method removed: {m.upper()} {path}" for m in methods if m not in new_paths[path]
        ]
    return problems


def _schemas(old: Spec, new: Spec) -> list[str]:
    problems: list[str] = []
    new_schemas = new.get("components", {}).get("schemas", {})
    for name, old_schema in old.get("components", {}).get("schemas", {}).items():
        if name not in new_schemas:
            problems.append(f"schema removed: {name}")
            continue
        problems += _schema_diff(name, old_schema, new_schemas[name])
    return problems


def _schema_diff(name: str, old: Spec, new: Spec) -> list[str]:
    problems: list[str] = []
    old_props, new_props = old.get("properties", {}), new.get("properties", {})
    for prop, old_def in old_props.items():
        if prop not in new_props:
            problems.append(f"property removed: {name}.{prop}")
        elif _type_of(old_def) != _type_of(new_props[prop]):
            problems.append(f"type changed: {name}.{prop}")
    newly_required = set(new.get("required", [])) - set(old.get("required", []))
    problems += [f"became required: {name}.{p}" for p in sorted(newly_required)]
    removed_enum = set(old.get("enum", [])) - set(new.get("enum", []))
    problems += [f"enum value removed: {name}={v}" for v in sorted(map(str, removed_enum))]
    return problems


def _type_of(definition: Spec) -> Any:
    # A $ref or anyOf counts as the type, so swapping one model for another is caught.
    return definition.get("type") or definition.get("$ref") or definition.get("anyOf")
