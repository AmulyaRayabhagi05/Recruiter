"""Write the current OpenAPI contract to docs/api/openapi.v1.json (the compat snapshot).

Run only for an intentional, additive API change; tests/compat compares against it.
"""

import json
import os
from pathlib import Path

os.environ.setdefault("APP_ENV", "mock")

from app.main import create_app  # noqa: E402  (env must be set before import)

OUT = Path(__file__).parents[1] / "docs" / "api" / "openapi.v1.json"


def main() -> None:
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(create_app().openapi(), indent=2) + "\n", encoding="utf-8")
    print(f"wrote {OUT}")


if __name__ == "__main__":
    main()
