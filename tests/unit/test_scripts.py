"""The helper scripts other code relies on: synthetic data and the cloud guard."""

import argparse
import io
import json
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from pypdf import PdfReader

from app.services.ingest_service import pdf_key
from app.services.kb_core import tags_for
from scripts import benchmark, check, results, tune_pool
from scripts.db_target import is_cloud, open_db
from scripts.relevance_eval import LABELS, Judged, Label, mean_precision, relevant, write_between
from scripts.resume_pdf import render
from scripts.seed_resumes import attach_pdfs
from scripts.synthetic_resumes import TODAY, generate, to_text
from tests.fakes.fake_file_store import FakeFileStore


def test_generate_is_deterministic() -> None:
    assert generate(20, seed=7) == generate(20, seed=7)
    assert generate(20, seed=7) != generate(20, seed=8)


def test_generated_resumes_are_consistent() -> None:
    resumes = generate(200)
    assert len({r.external_id for r in resumes}) == 200
    for r in resumes:
        assert (r.skill_ancestors, r.skill_categories) == tags_for(r.skills)
        assert r.jobs[0].end is None  # current job first
        assert r.years_experience is not None and r.years_experience > 0


def test_generated_resumes_read_like_real_ones() -> None:
    resumes = generate(300)
    # One or two listed skills never appear in the work (no ATS credit). A few still get
    # evidence honestly (AWS Lambda in the work shows AWS too).
    listed_only = [r for r in resumes if set(r.evidenced_skills) < set(r.skills)]
    assert len(listed_only) >= 0.97 * len(resumes)
    for r in resumes:
        assert r.projects and all(p.description and p.url for p in r.projects)
        assert all(len(j.bullets) >= 2 for j in r.jobs)
        assert r.summary and r.summary.startswith(r.jobs[0].title)
        text = to_text(r)
        assert all(b in text for j in r.jobs for b in j.bullets)
        assert "{" not in text  # every template slot was filled
        years = (TODAY - r.jobs[-1].start).days / 365.25  # type: ignore[operator]
        title = r.jobs[0].title
        if years < 2:
            assert title.startswith(("Junior", "Associate")), title
        if years >= 8:
            assert title.startswith(("Lead", "Group")), title


def test_resume_pdf_holds_the_whole_resume() -> None:
    r = generate(1, seed=3)[0]
    pdf = render(r)
    text = " ".join(page.extract_text() for page in PdfReader(io.BytesIO(pdf)).pages)
    for part in [r.name, r.jobs[0].company, r.projects[0].name, "PROFESSIONAL SUMMARY"]:
        assert part in text
    assert r.jobs[0].bullets[0][:30] in text.replace("\n", " ")


async def test_seed_attaches_a_stored_pdf_to_each_resume() -> None:
    files = FakeFileStore()
    resumes = generate(3)
    with ThreadPoolExecutor() as pool:
        out = await attach_pdfs(resumes, files, pool)
    for r in out:
        assert r.file is not None and r.file.filename == f"{r.external_id}.pdf"
        stored = files.files[pdf_key(r.file.sha256)]
        assert stored.startswith(b"%PDF") and len(stored) == r.file.size_bytes


@pytest.mark.parametrize(
    ("uri", "cloud"),
    [
        ("mongodb+srv://u:p@resumesearch.abc.mongodb.net", True),
        ("mongodb://localhost:27017/?directConnection=true", False),
    ],
)
def test_is_cloud(uri: str, cloud: bool) -> None:
    assert is_cloud(uri) is cloud


def test_open_db_refuses_cloud_without_flag() -> None:
    args = argparse.Namespace(uri="mongodb+srv://u:p@x.mongodb.net", db="d", allow_cloud=False)
    with pytest.raises(SystemExit, match="--allow-cloud"):
        open_db(args)


def test_relevance_labels_judge_the_true_profile(tmp_path: Path) -> None:
    doc = {
        "evidenced_skills": ["python"],
        "evidenced_ancestors": ["programming"],
        "titles": {"now": "Backend Engineer"},
        "years_experience": 6.0,
        "location": "Austin, TX",
        "certifications": [{"skills": ["aws"]}],
    }
    assert relevant(doc, Label("q", used=("python", "programming"), title=("backend",)))
    assert relevant(doc, Label("q", min_years=5, place="austin", cert="aws"))
    assert not relevant(doc, Label("q", used=("java",)))
    assert not relevant(doc, Label("q", max_years=5))
    assert not relevant(doc, Label("q", title=("frontend",)))
    assert not relevant({}, Label("q", min_years=1))  # unknown years never qualify

    page = tmp_path / "page.md"
    page.write_text("intro\n<!-- a -->\nold\n<!-- b -->\nend\n", encoding="utf-8")
    write_between(page, "new", "<!-- a -->", "<!-- b -->")
    assert page.read_text(encoding="utf-8") == "intro\n<!-- a -->\nnew\n<!-- b -->\nend\n"


# --- measured results and the gate's quality checks (Phase 8) ---


def test_results_save_one_section_and_keep_the_others(tmp_path: Path) -> None:
    path = tmp_path / "results.json"
    assert results.load(path) == {}
    results.save("latency", {"resumes": 11_000}, path)
    results.save("relevance", {"resumes": 11_000, "precision_at_10": 0.86}, path)
    saved = results.load(path)
    assert set(saved) == {"latency", "relevance"} and saved["latency"]["resumes"] == 11_000
    assert "measured_on" in saved["relevance"]


def test_timing_p95() -> None:
    assert results.Timing.of([1.0, 2.0, 30.0]) == (2.0, 30.0)  # few samples: the slowest
    many = results.Timing.of([float(i) for i in range(1, 101)])
    assert many.median_ms == 50.5 and 95 <= many.p95_ms <= 96


FAST = {"id": 5.0, "keyword": 100.0, "nlp_new": 250.0, "similar": 150.0, "job": 300.0}


def _measured(monkeypatch: pytest.MonkeyPatch, **sections: dict[str, object]) -> None:
    stamped = {k: {"measured_on": "2026-12-20", **v} for k, v in sections.items()}
    monkeypatch.setattr(check, "load", lambda: stamped)


def test_latency_check_passes_under_every_cap(monkeypatch: pytest.MonkeyPatch) -> None:
    _measured(monkeypatch, latency={"resumes": 11_000, "p95_ms": FAST})
    ok, detail = check.check_latency()
    assert ok and "nlp_new 250" in detail


@pytest.mark.parametrize(
    ("latency", "says"),
    [
        ({"resumes": 11_000, "p95_ms": {**FAST, "keyword": 151.0}}, "keyword 151.0 > 150"),
        ({"resumes": 11_000, "p95_ms": {"id": 5.0}}, "keyword ? > 150"),  # a kind not measured
        ({"resumes": 500, "p95_ms": FAST}, "measured on 500 resumes"),  # too small a set
    ],
)
def test_latency_check_fails(
    monkeypatch: pytest.MonkeyPatch, latency: dict[str, object], says: str
) -> None:
    _measured(monkeypatch, latency=latency)
    ok, detail = check.check_latency()
    assert not ok and says in detail


def test_relevance_check(monkeypatch: pytest.MonkeyPatch) -> None:
    _measured(monkeypatch, relevance={"resumes": 11_000, "precision_at_10": 0.86})
    assert check.check_relevance()[0]
    _measured(monkeypatch, relevance={"resumes": 11_000, "precision_at_10": 0.79})
    low = "precision@10 0.79 < 0.8 (on 11,000 resumes, 2026-12-20)"
    assert check.check_relevance() == (False, low)
    _measured(monkeypatch)
    assert check.check_relevance() == (False, "not measured: run python -m scripts.relevance_eval")


def test_benchmark_cases_use_distinct_queries_and_ids() -> None:
    ids = ["a" * 24, "b" * 24]
    cases = benchmark.cases(ids)
    assert len(cases["id"]) == len(cases["similar"]) == 2
    assert len(cases["nlp_new"]) == len(cases["keyword"]) == len(cases["job"]) == 5 * len(LABELS)
    jobs = benchmark.job_requirements(50)
    assert all(4 <= len(j["skills"]) <= 6 and len(j["nice_to_have"]) <= 3 for j in jobs)
    assert len({json.dumps(j) for j in jobs}) == 50  # all different: no cache flatters them
    table = benchmark.render({"id": results.Timing(4.0, 9.6)}, 11_000, "bge")
    assert "| ID lookup (`GET /resumes/{id}`) | 4 ms | 10 ms |" in table and "11,000" in table


def test_tune_pool_table_has_a_row_per_pool() -> None:
    judged = [Judged(LABELS[0], [], [True] * 9 + [False], 10, ms) for ms in (50.0, 70.0)]
    table = tune_pool.render({300: judged})
    assert "| 300 | 0.900 | 60 ms | 70 ms |" in table
    assert mean_precision(judged) == 0.9


def _npm(monkeypatch: pytest.MonkeyPatch, fails: str | None = None) -> list[list[str]]:
    """Fake npm: every script passes and prints vitest's summary, except `fails`."""
    ran: list[list[str]] = []

    def run(args: list[str], cwd: Path = check.ROOT) -> subprocess.CompletedProcess[str]:
        ran.append(args)
        code = 1 if args[-1] == fails else 0
        return subprocess.CompletedProcess(args, code, " Tests  16 passed (16)\n", "boom")

    monkeypatch.setattr(check.shutil, "which", lambda _: "npm")
    monkeypatch.setattr(check, "_run", run)
    return ran


def test_web_check_runs_types_then_tests(monkeypatch: pytest.MonkeyPatch) -> None:
    ran = _npm(monkeypatch)
    assert check.check_web() == (True, "types ok; 16 passed; coverage >= 85%")
    assert ran == [["npm", "run", "typecheck"], ["npm", "run", "coverage"]]


def test_web_check_fails_on_a_failing_script(monkeypatch: pytest.MonkeyPatch) -> None:
    ran = _npm(monkeypatch, fails="typecheck")
    ok, detail = check.check_web()
    assert not ok and detail.startswith("npm run typecheck:") and "boom" in detail
    assert len(ran) == 1  # tests don't run on code that doesn't type-check


def test_web_check_needs_npm(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(check.shutil, "which", lambda _: None)
    assert check.check_web() == (False, "npm not found: install Node 22, then cd web && npm ci")
