"""Measured results that the gate checks: latency (scripts.benchmark) and relevance
(scripts.relevance_eval), kept in one committed file.

A committed file (vs measuring inside the gate): a fair measurement needs the 11k-resume
set and the real embedding model, which CI doesn't have and which takes minutes. Trade-off:
the gate checks the last measurement, so rerun both scripts when search changes (the
coding skill's end-of-phase step says so).
"""

import json
import statistics
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, NamedTuple

RESULTS = Path(__file__).parents[1] / "docs" / "eval" / "results.json"
REPORT = Path(__file__).parents[1] / "docs" / "report.md"  # the Phase 8 report's tables


class Timing(NamedTuple):
    median_ms: float
    p95_ms: float

    @classmethod
    def of(cls, times_ms: list[float]) -> "Timing":
        """Median and 95th percentile; with under 20 samples the p95 is the slowest one."""
        enough = len(times_ms) >= 20
        p95 = statistics.quantiles(times_ms, n=20)[18] if enough else max(times_ms)
        return cls(statistics.median(times_ms), p95)


def load(path: Path = RESULTS) -> dict[str, Any]:
    if not path.exists():
        return {}
    data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return data


def save(section: str, data: dict[str, Any], path: Path = RESULTS) -> None:
    """Replace one section (e.g. "latency"), keeping the others, stamped with today's date."""
    results = load(path)
    results[section] = {"measured_on": datetime.now(UTC).date().isoformat(), **data}
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(results, indent=2, sort_keys=True) + "\n", encoding="utf-8")
