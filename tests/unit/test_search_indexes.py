"""Search index management, offline. Real creation is in the integration tests."""

from typing import Any

import pytest
from pymongo.errors import OperationFailure

from app.repositories.indexes import (
    RESUME_SEARCH_DEFINITION,
    RESUME_SEARCH_INDEX,
    RESUME_VECTOR_INDEX,
    SEARCH_NOT_ENABLED,
    contains,
    ensure_search_indexes,
    vector_definition,
    wait_until_searchable,
)


def test_contains_ignores_defaults_atlas_adds() -> None:
    wanted = {"fields": {"a": [{"type": "string"}, {"type": "token"}]}}
    echoed = {"fields": {"a": [{"type": "token"}, {"type": "string", "norms": "include"}]}}
    assert contains(echoed, wanted)
    assert not contains({"fields": {"a": [{"type": "string"}]}}, wanted)  # one missing
    assert not contains({"fields": {}}, wanted)
    assert not contains(None, wanted)
    assert contains(3, 3) and not contains("x", "y")


class _Cursor:
    def __init__(self, items: list[dict[str, Any]]) -> None:
        self._items = iter(items)

    def __aiter__(self) -> "_Cursor":
        return self

    async def __anext__(self) -> dict[str, Any]:
        try:
            return next(self._items)
        except StopIteration:
            raise StopAsyncIteration from None


class _Col:
    def __init__(self, existing: list[dict[str, Any]], fail: int | None = None) -> None:
        self.existing, self.fail = existing, fail
        self.created: list[Any] = []
        self.updated: list[str] = []

    async def list_search_indexes(self, name: str | None = None) -> _Cursor:
        if self.fail is not None:
            raise OperationFailure("no search", code=self.fail)
        return _Cursor(self.existing)

    async def create_search_index(self, model: Any) -> None:
        self.created.append(model)

    async def update_search_index(self, name: str, definition: Any) -> None:
        self.updated.append(name)


def _db(col: _Col) -> Any:
    return {"resumes": col}


BOTH = [RESUME_SEARCH_INDEX, RESUME_VECTOR_INDEX]
CURRENT = [
    {"name": RESUME_SEARCH_INDEX, "latestDefinition": RESUME_SEARCH_DEFINITION},
    {"name": RESUME_VECTOR_INDEX, "latestDefinition": vector_definition(384)},
]


async def test_creates_missing_then_leaves_an_unchanged_index_alone() -> None:
    col = _Col([])
    assert await ensure_search_indexes(_db(col)) == BOTH
    assert [m.document.get("type") for m in col.created] == [None, "vectorSearch"]
    same = _Col(CURRENT)
    assert await ensure_search_indexes(_db(same)) == []
    assert same.created == [] and same.updated == []


async def test_updates_a_changed_definition() -> None:
    col = _Col([CURRENT[0], {"name": RESUME_VECTOR_INDEX, "latestDefinition": {"fields": []}}])
    assert await ensure_search_indexes(_db(col), dim=768) == [RESUME_VECTOR_INDEX]
    assert col.updated == [RESUME_VECTOR_INDEX]


def test_vector_index_has_the_model_size_and_the_id_filters() -> None:
    fields = vector_definition(384)["fields"]
    assert fields[0] == {
        "type": "vector",
        "path": "embedding",
        "numDimensions": 384,
        "similarity": "cosine",
    }
    assert {"type": "filter", "path": "skill_categories"} in fields


async def test_plain_mongodb_without_search_is_tolerated() -> None:
    assert await ensure_search_indexes(_db(_Col([], fail=SEARCH_NOT_ENABLED))) == []


async def test_other_failures_propagate() -> None:
    with pytest.raises(OperationFailure):
        await ensure_search_indexes(_db(_Col([], fail=13)))


async def test_waiting_for_an_index_that_never_becomes_queryable_times_out() -> None:
    class Building(_Col):
        async def list_search_indexes(self, name: str | None = None) -> _Cursor:
            return _Cursor([{"name": RESUME_SEARCH_INDEX, "queryable": False}])

    with pytest.raises(TimeoutError):
        await wait_until_searchable(_db(Building([])), 1, timeout_s=0.6)
