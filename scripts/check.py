"""The metrics gate. Every phase/PR must pass this, locally and in CI.

    python -m scripts.check            # full gate
    python -m scripts.check --fast     # skip the slower duplicate-code scan

Prints one pass/fail table and exits non-zero if anything fails.
Thresholds live here and nowhere else (see the coding skill for the why).
"""

import json
import re
import shutil
import subprocess
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from scripts.results import load

ROOT = Path(__file__).parents[1]
WEB = ROOT / "web"
PY = sys.executable

COVERAGE_MIN_TOTAL = 85
COVERAGE_MIN_SERVICES = 90
SERVICES_DIR = "app/services/"
DUPLICATE_MIN_LINES = 6
# Search quality (Phase 8). Measured on the full set by scripts.benchmark and
# scripts.relevance_eval and committed in docs/eval/results.json; see scripts/results.py
# for why the gate reads the last measurement instead of measuring.
# Job matching asks far more than a query (decision 010) and runs once per edit.
LATENCY_P95_MS = {"id": 50, "keyword": 150, "nlp_new": 300, "similar": 300, "job": 400}
PRECISION_MIN = 0.8
MEASURED_MIN_RESUMES = 10_000


@dataclass
class Result:
    name: str
    ok: bool
    detail: str
    seconds: float


def _run(args: list[str], cwd: Path = ROOT) -> subprocess.CompletedProcess[str]:
    return subprocess.run(args, cwd=cwd, capture_output=True, text=True, check=False)


def _tail(text: str, lines: int = 15) -> str:
    return "\n".join(text.strip().splitlines()[-lines:])


def check_ruff_lint() -> tuple[bool, str]:
    p = _run([PY, "-m", "ruff", "check", "."])
    return p.returncode == 0, "0 errors" if p.returncode == 0 else _tail(p.stdout)


def check_ruff_format() -> tuple[bool, str]:
    p = _run([PY, "-m", "ruff", "format", "--check", "."])
    return p.returncode == 0, "formatted" if p.returncode == 0 else _tail(p.stdout)


def check_mypy() -> tuple[bool, str]:
    p = _run([PY, "-m", "mypy"])
    return p.returncode == 0, _tail(p.stdout, 1) if p.returncode == 0 else _tail(p.stdout)


def check_tests_and_coverage() -> tuple[bool, str]:
    # Includes integration tests, so MongoDB must be up (docker compose up -d mongo):
    # repositories are only exercised there, and skipping them would hide gaps.
    p = _run([
        PY, "-m", "pytest", "-p", "no:warnings",
        "--cov=app", "--cov-branch", "--cov-report=json:coverage.json",
    ])  # fmt: skip
    if p.returncode != 0:
        return False, _tail(p.stdout)
    data = json.loads((ROOT / "coverage.json").read_text(encoding="utf-8"))
    total = data["totals"]["percent_covered"]
    low = [
        f"{f} {v['summary']['percent_covered']:.0f}%"
        for f, v in data["files"].items()
        if f.replace("\\", "/").startswith(SERVICES_DIR)
        and v["summary"]["percent_covered"] < COVERAGE_MIN_SERVICES
    ]
    passed = _tail(p.stdout, 1)
    if total < COVERAGE_MIN_TOTAL:
        return False, f"{passed}; coverage {total:.1f}% < {COVERAGE_MIN_TOTAL}%"
    if low:
        return False, f"services below {COVERAGE_MIN_SERVICES}%: " + ", ".join(low)
    return True, f"{passed}; coverage {total:.1f}%"


def check_complexity() -> tuple[bool, str]:
    # radon -n C lists only functions graded C or worse (cyclomatic complexity > 10).
    p = _run([PY, "-m", "radon", "cc", "app", "-n", "C", "-s"])
    out = p.stdout.strip()
    return not out, "all functions <= 10" if not out else _tail(out)


def check_maintainability() -> tuple[bool, str]:
    # radon -n B lists only modules graded below A.
    p = _run([PY, "-m", "radon", "mi", "app", "-n", "B", "-s"])
    out = p.stdout.strip()
    return not out, "all modules grade A" if not out else _tail(out)


def check_duplication() -> tuple[bool, str]:
    p = _run([
        PY, "-m", "pylint", "app", "tests", "scripts", "--disable=all",
        "--enable=duplicate-code", f"--min-similarity-lines={DUPLICATE_MIN_LINES}",
        "--score=n",
    ])  # fmt: skip
    return p.returncode == 0, "no duplicate blocks" if p.returncode == 0 else _tail(p.stdout)


def check_web() -> tuple[bool, str]:
    """The UI's gate: strict TypeScript, then its tests with the same coverage bar as the
    Python code (thresholds in web/vite.config.ts). Needs `npm ci` in web/ first."""
    npm = shutil.which("npm")  # npm.cmd on Windows, so not a bare "npm"
    if npm is None:
        return False, "npm not found: install Node 22, then cd web && npm ci"
    tests = ""
    for script in ("typecheck", "coverage"):
        p = _run([npm, "run", script], cwd=WEB)
        if p.returncode != 0:
            return False, f"npm run {script}: " + _tail(p.stdout + p.stderr)
        found = re.search(r"Tests\s+(\d+ passed)", p.stdout)
        tests = found.group(1) if found else tests
    return True, f"types ok; {tests or 'tests passed'}; coverage >= 85%"


def _measured(section: str) -> tuple[dict[str, Any] | None, str]:
    found = load().get(section)
    if not found:
        return None, f"not measured: run python -m scripts.{SCRIPTS[section]}"
    if found["resumes"] < MEASURED_MIN_RESUMES:
        return None, f"measured on {found['resumes']:,} resumes (< {MEASURED_MIN_RESUMES:,})"
    return found, f"on {found['resumes']:,} resumes, {found['measured_on']}"


SCRIPTS = {"latency": "benchmark", "relevance": "relevance_eval"}


def check_latency() -> tuple[bool, str]:
    found, where = _measured("latency")
    if found is None:
        return False, where
    p95 = found["p95_ms"]
    slow = [f"{k} {p95.get(k, '?')} > {cap}" for k, cap in LATENCY_P95_MS.items()
            if p95.get(k, float("inf")) > cap]  # fmt: skip
    shown = ", ".join(f"{k} {p95[k]:.0f}" for k in LATENCY_P95_MS if k in p95)
    return not slow, f"p95 ms: {', '.join(slow) if slow else shown} ({where})"


def check_relevance() -> tuple[bool, str]:
    found, where = _measured("relevance")
    if found is None:
        return False, where
    precision = found["precision_at_10"]
    ok = precision >= PRECISION_MIN
    return ok, f"precision@10 {precision:.2f} {'>=' if ok else '<'} {PRECISION_MIN} ({where})"


CHECKS: list[tuple[str, Callable[[], tuple[bool, str]], bool]] = [
    # (name, function, slow)
    ("lint (ruff)", check_ruff_lint, False),
    ("format (ruff)", check_ruff_format, False),
    ("types (mypy --strict)", check_mypy, False),
    ("tests + coverage", check_tests_and_coverage, False),
    ("complexity (radon cc)", check_complexity, False),
    ("maintainability (radon mi)", check_maintainability, False),
    (f"duplication (>= {DUPLICATE_MIN_LINES} lines)", check_duplication, True),
    ("web UI (tsc + vitest)", check_web, False),
    ("latency (p95, measured)", check_latency, False),
    ("relevance (measured)", check_relevance, False),
]


def main() -> int:
    fast = "--fast" in sys.argv
    results: list[Result] = []
    for name, fn, slow in CHECKS:
        if fast and slow:
            continue
        start = time.perf_counter()
        ok, detail = fn()
        results.append(Result(name, ok, detail, time.perf_counter() - start))

    width = max(len(r.name) for r in results)
    print(f"\n{'check'.ljust(width)}  result  time   detail")
    print("-" * (width + 40))
    for r in results:
        first, *rest = r.detail.splitlines() or [""]
        mark = "PASS" if r.ok else "FAIL"
        print(f"{r.name.ljust(width)}  {mark:<6}  {r.seconds:4.1f}s  {first}")
        for line in rest:
            print(f"{'':{width + 22}}{line}")
    failed = [r.name for r in results if not r.ok]
    print("-" * (width + 40))
    print("GATE: PASS" if not failed else f"GATE: FAIL ({', '.join(failed)})")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
