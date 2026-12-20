"""Pure document mapping in the Mongo repository (no database needed)."""

from datetime import UTC, datetime

import pytest
from bson import ObjectId

from app.models.resume import CURRENT_SCHEMA_VERSION
from app.repositories import resume_repository as rr
from app.repositories.resume_repository import page_after_filter, to_resume, upgrade_document

NOW = datetime(2026, 1, 1, tzinfo=UTC)


def _doc(**fields: object) -> dict[str, object]:
    return {
        "_id": ObjectId("a" * 24),
        "name": "Ada",
        "created_at": NOW,
        "updated_at": NOW,
        **fields,
    }


def test_to_resume_maps_id_and_ignores_unknown_fields() -> None:
    r = to_resume(_doc(schema_version=1, future_field="x"))
    assert r.id == "a" * 24
    assert r.name == "Ada"


def test_to_resume_does_not_mutate_input() -> None:
    doc = _doc()
    to_resume(doc)
    assert "_id" in doc


def test_job_dates_stored_as_datetimes_read_back_as_dates() -> None:
    r = to_resume(_doc(jobs=[{"company": "Acme", "title": "Dev", "start": datetime(2020, 5, 1)}]))
    assert str(r.jobs[0].start) == "2020-05-01"


def test_missing_schema_version_is_treated_as_v1_and_upgraded() -> None:
    doc = upgrade_document(_doc())
    assert doc["schema_version"] == CURRENT_SCHEMA_VERSION
    assert doc["certifications"] == []
    assert doc["contact"] is None


def test_v1_to_v2_keeps_existing_values() -> None:
    doc = upgrade_document(_doc(schema_version=1, skills=["aws"]))
    assert doc["skills"] == ["aws"]
    assert doc["projects"] == []


def test_embedding_is_not_exposed_on_the_model() -> None:
    r = to_resume(_doc(schema_version=2, embedding=[0.1, 0.2]))
    assert "embedding" not in r.model_dump()


def test_upgrades_run_in_order(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[int] = []

    def step(n: int):  # type: ignore[no-untyped-def]
        def up(d: dict[str, object]) -> dict[str, object]:
            calls.append(n)
            return d

        return up

    monkeypatch.setattr(rr, "CURRENT_SCHEMA_VERSION", 3)
    monkeypatch.setattr(rr, "UPGRADES", {1: step(1), 2: step(2)})
    doc = upgrade_document(_doc(schema_version=1))
    assert calls == [1, 2]
    assert doc["schema_version"] == 3


def test_newer_document_is_left_as_is() -> None:
    doc = upgrade_document(_doc(schema_version=CURRENT_SCHEMA_VERSION + 1))
    assert doc["schema_version"] == CURRENT_SCHEMA_VERSION + 1


def test_page_after_filter_uses_tie_breaker() -> None:
    f = page_after_filter((NOW, "b" * 24))
    assert f == {
        "$or": [
            {"updated_at": {"$lt": NOW}},
            {"updated_at": NOW, "_id": {"$lt": ObjectId("b" * 24)}},
        ]
    }


def test_title_levels_from_jobs() -> None:
    from datetime import date

    from app.models.resume import Job, title_levels

    jobs = [Job(company="A", title="SRE", start=date(2020, 1, 1))]
    assert title_levels([], {}).now is None
    levels = title_levels(jobs, {"SRE": {"devops"}})
    assert (levels.now, levels.before, levels.now_categories) == ("SRE", None, ["devops"])
