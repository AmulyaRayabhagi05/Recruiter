"""Check that a query is served by an index (no full collection scan)."""

from typing import Any

from pymongo.asynchronous.collection import AsyncCollection

from app.repositories.mongo import Document


def _stages(plan: dict[str, Any]) -> list[str]:
    found = [plan.get("stage", "")]
    for key in ("inputStage", "queryPlan"):
        if key in plan:
            found += _stages(plan[key])
    for child in plan.get("inputStages", []):
        found += _stages(child)
    return found


async def plan_stages(
    col: AsyncCollection[Document],
    query: Document,
    sort: list[tuple[str, int]] | None = None,
    limit: int = 0,
) -> list[str]:
    cursor = col.find(query)
    if sort:
        cursor = cursor.sort(sort)
    if limit:
        cursor = cursor.limit(limit)
    explained = await cursor.explain()
    return _stages(explained["queryPlanner"]["winningPlan"])


async def assert_uses_index(
    col: AsyncCollection[Document],
    query: Document,
    sort: list[tuple[str, int]] | None = None,
    limit: int = 0,
) -> None:
    stages = await plan_stages(col, query, sort, limit)
    assert "COLLSCAN" not in stages, f"collection scan: {stages}"
    assert any(s in ("IXSCAN", "IDHACK", "EXPRESS_IXSCAN", "EXPRESS_IDHACK") for s in stages), (
        stages
    )
