"""KAN-661: the nightly workflow (test.yml) runs the full SQLite fast lane without a test
database URL. A red fast lane reports on its own `sqlite-lane-red` issue and no longer turns
the night red (KAN-1092, ADR-337; tests/test_ci_nightly_schedule.py). It never
gates a merge (ADR-011): no pull-request or push workflow runs it. Pinned so a workflow
edit cannot drop it silently.

KAN-908 (ADR-248): it runs once a week - on the night Sunday's cron entry fires, even when
that night's head is already green, or on a dispatch that asks for it. When is pinned by
tests/test_ci_billed_minutes.py, which runs the workflow's own rule.
"""

from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent


def _workflow(name: str) -> dict:
    return yaml.safe_load((ROOT / ".github" / "workflows" / name).read_text(encoding="utf-8"))


def _runs(job: dict) -> list[dict]:
    return [step for step in job["steps"] if "run" in step]


def test_the_nightly_run_runs_the_full_sqlite_fast_lane():
    jobs = _workflow("test.yml")["jobs"]
    job = jobs["sqlite-fast-lane"]

    runs = [step["run"] for step in _runs(job) if "pytest" in step["run"]]
    assert runs == ["env -u DMS_TEST_DATABASE_URL python -m pytest -n auto"]
    # SQLite only: no Postgres service, no test database named anywhere in the job.
    assert "services" not in job
    assert "DMS_TEST_DATABASE_URL" not in str(job.get("env", {}))
    assert all("DMS_TEST_DATABASE_URL" not in str(step.get("env", {})) for step in job["steps"])
    # Run when `freshness` says it is the fast lane's night (not tied to `skip`: a green
    # Sunday still runs it); the alert still waits for it.
    assert job["needs"] == "freshness"
    assert job["if"] == "${{ needs.freshness.outputs.sqlite == 'true' }}"
    assert "sqlite" in jobs["freshness"]["outputs"]
    assert "sqlite-fast-lane" in jobs["alert"]["needs"]


def test_no_pull_request_workflow_runs_the_sqlite_lane():
    """ADR-011: the fast lane never gates a merge."""

    for path in sorted((ROOT / ".github" / "workflows").glob("*.yml")):
        workflow = yaml.safe_load(path.read_text(encoding="utf-8"))
        triggers = workflow.get("on", workflow.get(True)) or {}
        if "pull_request" not in triggers and "push" not in triggers:
            continue
        assert "-u DMS_TEST_DATABASE_URL" not in path.read_text(encoding="utf-8"), path.name
