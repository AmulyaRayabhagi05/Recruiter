"""The live API must stay backward compatible with the committed v1 snapshot.

When a change is intentionally additive, refresh the snapshot:
    python -m scripts.export_openapi
and commit docs/api/openapi.v1.json together with the change.
"""

import json
from pathlib import Path

from fastapi import FastAPI

from tests.compat.openapi_compat import find_breaking_changes

SNAPSHOT = Path(__file__).parents[2] / "docs" / "api" / "openapi.v1.json"


def test_api_is_backward_compatible_with_snapshot(app: FastAPI) -> None:
    old = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
    breaks = find_breaking_changes(old, app.openapi())
    assert breaks == [], "Breaking API changes in v1:\n" + "\n".join(breaks)
