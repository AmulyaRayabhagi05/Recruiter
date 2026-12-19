"""The compat checker itself must catch each kind of break, and allow additive changes."""

import copy

from tests.compat.openapi_compat import find_breaking_changes

BASE = {
    "paths": {"/api/v1/resumes/{id}": {"get": {}, "delete": {}}},
    "components": {
        "schemas": {
            "Resume": {
                "properties": {"id": {"type": "string"}, "years": {"type": "integer"}},
                "required": ["id"],
            },
            "Level": {"enum": ["junior", "senior"]},
        }
    },
}


def _changed(mutate):  # type: ignore[no-untyped-def]
    new = copy.deepcopy(BASE)
    mutate(new)
    return find_breaking_changes(BASE, new)


def test_identical_specs_have_no_breaks() -> None:
    assert find_breaking_changes(BASE, copy.deepcopy(BASE)) == []


def test_additive_changes_are_allowed() -> None:
    def add(s):  # type: ignore[no-untyped-def]
        s["paths"]["/api/v1/search"] = {"get": {}}
        s["components"]["schemas"]["Resume"]["properties"]["email"] = {"type": "string"}
        s["components"]["schemas"]["Level"]["enum"].append("lead")
        s["components"]["schemas"]["New"] = {}

    assert _changed(add) == []


def test_removed_path() -> None:
    assert _changed(lambda s: s["paths"].clear()) == ["path removed: /api/v1/resumes/{id}"]


def test_removed_method() -> None:
    assert _changed(lambda s: s["paths"]["/api/v1/resumes/{id}"].pop("delete")) == [
        "method removed: DELETE /api/v1/resumes/{id}"
    ]


def test_removed_schema() -> None:
    assert _changed(lambda s: s["components"]["schemas"].pop("Level")) == ["schema removed: Level"]


def test_removed_property() -> None:
    assert _changed(lambda s: s["components"]["schemas"]["Resume"]["properties"].pop("years")) == [
        "property removed: Resume.years"
    ]


def test_type_change() -> None:
    def retype(s):  # type: ignore[no-untyped-def]
        s["components"]["schemas"]["Resume"]["properties"]["years"] = {"type": "string"}

    assert _changed(retype) == ["type changed: Resume.years"]


def test_newly_required_property() -> None:
    assert _changed(lambda s: s["components"]["schemas"]["Resume"]["required"].append("years")) == [
        "became required: Resume.years"
    ]


def test_removed_enum_value() -> None:
    assert _changed(lambda s: s["components"]["schemas"]["Level"]["enum"].remove("junior")) == [
        "enum value removed: Level=junior"
    ]
