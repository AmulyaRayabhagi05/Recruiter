"""Documents written by every earlier schema version must still load.

When CURRENT_SCHEMA_VERSION goes up, keep the old fixture and add resume_v<N>.json:
data already in Atlas is never rewritten, so old shapes live forever.
"""

import json
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest
from bson import ObjectId

from app.models.resume import CURRENT_SCHEMA_VERSION
from app.repositories.resume_repository import to_resume

FIXTURES = Path(__file__).parent / "fixtures"
DATE_FIELDS = {"start", "end", "created_at", "updated_at"}


def _as_stored(obj: Any) -> Any:
    """JSON fixture -> the BSON types Mongo would hand back (ObjectId, datetime)."""
    if isinstance(obj, dict):
        return {
            k: ObjectId(v)
            if k == "_id"
            else datetime.fromisoformat(v)
            if k in DATE_FIELDS and v
            else _as_stored(v)
            for k, v in obj.items()
        }
    if isinstance(obj, list):
        return [_as_stored(v) for v in obj]
    return obj


@pytest.mark.parametrize("fixture", sorted(FIXTURES.glob("resume_v*.json")), ids=lambda p: p.stem)
def test_old_documents_still_load(fixture: Path) -> None:
    doc = _as_stored(json.loads(fixture.read_text(encoding="utf-8")))
    resume = to_resume(doc)
    assert resume.id == str(doc["_id"])
    assert resume.name
    assert "embedding" not in resume.model_dump()


def test_a_fixture_exists_for_every_schema_version() -> None:
    versions = {int(p.stem.removeprefix("resume_v")) for p in FIXTURES.glob("resume_v*.json")}
    assert versions == set(range(1, CURRENT_SCHEMA_VERSION + 1))
