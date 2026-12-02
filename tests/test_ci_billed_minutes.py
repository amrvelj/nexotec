"""KAN-908 (ADR-248): the nightly workflow fits the 3,000 billed minutes a month (KAN-610) without
dropping a check.

GitHub bills every job rounded up to a whole minute. So test.yml runs the light checks in one job
(`static`), the three Postgres smoke tests in one job (`postgres-smoke`) and the SQLite fast lane
once a week; every Python job caches pip, and the caches written on main are what pr.yml's
pr-light reads. These tests pin that every check of the jobs that were folded still runs, that a
failing step does not hide the ones after it, and when the weekly lane runs - by executing the
workflow's own shell rule.
"""

import os
import re
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
WORKFLOWS = ROOT / ".github" / "workflows"


def _workflow(name: str) -> dict:
    return yaml.safe_load((WORKFLOWS / name).read_text(encoding="utf-8"))


def _nightly_jobs() -> dict:
    return _workflow("test.yml")["jobs"]


def _runs(job: dict) -> list[str]:
    return [step["run"] for step in job["steps"] if "run" in step]


def _uses(job: dict) -> list[str]:
    return [step["uses"] for step in job["steps"] if "uses" in step]


def _not_cancelled(step: dict) -> bool:
    return step.get("if") == "${{ !cancelled() }}"


def test_the_alert_waits_for_every_job_of_the_night():
    """A red job of any kind opens the nightly-red issue: none is left out of `alert`'s needs."""

    jobs = _nightly_jobs()
    assert set(jobs["alert"]["needs"]) == set(jobs) - {"alert"}


def test_the_static_job_runs_every_check_of_the_five_jobs_it_replaced():
    job = _nightly_jobs()["static"]
    runs = _runs(job)

    assert "lint-imports" in runs
    assert "ruff check app tests scripts" in runs
    assert "mypy app scripts" in runs
    assert "python scripts/check_render_yaml.py" in runs
    secret_scan = next(step for step in job["steps"] if step.get("uses", "").startswith("trufflesecurity/trufflehog@"))
    assert secret_scan["with"]["extra_args"] == "--only-verified"
    docker = next(step for step in job["steps"] if step.get("uses", "").startswith("docker/build-push-action@"))
    assert docker["with"]["context"] == "."
    assert docker["with"]["push"] is False
    # Main writes the image's layers to the Actions cache; pull requests read them.
    assert docker["with"]["cache-to"].startswith("type=gha")
    # TruffleHog scans the history.
    assert job["steps"][0]["with"]["fetch-depth"] == 0


def test_the_postgres_smoke_job_runs_all_three_smoke_tests():
    runs = _runs(_nightly_jobs()["postgres-smoke"])
    joined = "\n".join(runs)

    # The round trip from empty, over seeded rows.
    assert "alembic downgrade d2f7b0e9c453" in runs
    assert "python scripts/seed_migration_smoke_test.py" in runs
    assert 'python -m tests.schema_diff_support "$DMS_DATABASE_URL" --fail' in runs
    assert "python scripts/check_concurrent_alembic_upgrade.py --repeat 3" in runs
    # The upgrade from the previously proven commit's heads.
    assert "git worktree add /tmp/main-heads-checkout" in joined
    assert "python scripts/seed_migration_smoke_test.py --upgrade-from-main" in runs
    assert "python scripts/verify_migration_smoke_test_seed.py" in runs
    # The real outbox worker entrypoint.
    assert "python -m app.worker" in runs
    assert "python scripts/publish_outbox_ci_probe.py" in joined
    assert any(run.startswith("python scripts/verify_outbox_ci_probe.py") for run in runs)


def test_each_smoke_part_has_a_database_of_its_own():
    """Before the fold each smoke test had a Postgres of its own; now each part has a database."""

    job = _nightly_jobs()["postgres-smoke"]
    default = job["env"]["DMS_DATABASE_URL"].rsplit("/", 1)[1]
    created = next(step["run"] for step in job["steps"] if step.get("name", "").startswith("create the databases"))
    seen = {default}
    for step in job["steps"]:
        url = (step.get("env") or {}).get("DMS_DATABASE_URL")
        if url:
            name = url.rsplit("/", 1)[1]
            assert f'"{name}"' in created, f"{step.get('name')} uses {name}, which no step creates"
            seen.add(name)
    assert seen == {"dms_platform_migration_smoke", "dms_platform_migration_upgrade", "dms_platform_outbox_smoke"}
    worker = next(step for step in job["steps"] if step.get("run") == "python -m app.worker")
    assert worker["env"]["DMS_ENVIRONMENT"] == "development"
    assert worker["env"]["DMS_OUTBOX_WORKER_MAX_ITERATIONS"] == "5"


@pytest.mark.parametrize("job_name", ["static", "postgres-smoke"])
def test_a_failing_check_does_not_hide_the_checks_after_it(job_name):
    """Every check after the setup runs even when an earlier one failed, as in separate jobs."""

    steps = _nightly_jobs()[job_name]["steps"]
    if job_name == "static":
        # Everything after the checkout and the secret scan.
        checks = steps[2:]
    else:
        # Everything after the checkout, the Python setup, the install and the database creation.
        first = next(i for i, step in enumerate(steps) if step.get("name") == "alembic upgrade heads (from empty)")
        checks = steps[first:]
    assert checks
    left_out = [step.get("name") or step.get("uses") for step in checks if not _not_cancelled(step)]
    assert left_out == []


def test_every_python_job_caches_pip():
    for name, workflow in (("test.yml", _workflow("test.yml")), ("pr.yml", _workflow("pr.yml"))):
        for job_name, job in workflow["jobs"].items():
            for step in job.get("steps", []):
                if step.get("uses", "").startswith("actions/setup-python@"):
                    assert step["with"].get("cache") == "pip", f"{name} {job_name}"
                    assert step["with"].get("cache-dependency-path") == "pyproject.toml", f"{name} {job_name}"


def test_main_writes_the_mypy_cache_and_pull_requests_only_read_it():
    static = _nightly_jobs()["static"]
    # The night's mypy runs from scratch: the job saves the cache and restores none.
    assert not any(use.startswith(("actions/cache@", "actions/cache/restore@")) for use in _uses(static))
    writes = [step for step in static["steps"] if step.get("uses", "").startswith("actions/cache/save@")]
    assert [step["with"]["path"] for step in writes] == [".mypy_cache"]
    mypy = next(i for i, step in enumerate(static["steps"]) if step.get("run") == "mypy app scripts")
    assert static["steps"].index(writes[0]) > mypy

    light = _workflow("pr.yml")["jobs"]["pr-light"]
    uses = _uses(light)
    assert not any(use.startswith("actions/cache@") for use in uses), "a pull request writes no cache"
    restore = next(step for step in light["steps"] if step.get("uses", "").startswith("actions/cache/restore@"))
    assert restore["with"]["path"] == ".mypy_cache"
    # pr-light restores the newest cache main wrote under the same dependency set.
    prefix = writes[0]["with"]["key"].removesuffix("${{ github.sha }}")
    assert restore["with"]["restore-keys"] == prefix
    docker = next(step for step in light["steps"] if step.get("uses", "").startswith("docker/build-push-action@"))
    assert docker["with"]["cache-from"] == "type=gha"
    assert "cache-to" not in docker["with"]


def test_the_postgres_lane_still_runs_the_whole_suite():
    """ADR-011, KAN-610's «Do not touch»: no test is skipped to save minutes."""

    job = _nightly_jobs()["postgres"]
    assert job["if"] == "${{ needs.freshness.outputs.skip != 'true' }}"
    assert "pytest -n auto" in _runs(job)


def _sqlite_rule() -> str:
    """The workflow's own shell rule that decides the fast lane's night, cut from `freshness`."""

    script = _nightly_jobs()["freshness"]["steps"][0]["run"]
    match = re.search(r'^if \[ "\$SQLITE_ASKED".*?^fi$', script, re.MULTILINE | re.DOTALL)
    assert match, "freshness no longer decides the SQLite fast lane's night"
    return match.group(0)


def _crons() -> list[str]:
    return [entry["cron"] for entry in _workflow("test.yml")[True]["schedule"]]


def test_sundays_night_has_a_cron_entry_of_its_own():
    """The run names the entry that fired it, so a late start cannot move the lane to another day."""

    assert _crons() == ["17 2 * * 1-6", "17 2 * * 0"]


@pytest.mark.parametrize(
    ("schedule", "asked", "expected"),
    [
        ("17 2 * * 0", "", "true"),  # Sunday's night, however late it starts
        ("17 2 * * 1-6", "", "false"),
        ("", "true", "true"),  # a dispatch that asks for it
        ("", "false", "false"),
    ],
)
def test_the_fast_lane_runs_on_sundays_night_or_when_a_dispatch_asks(tmp_path, schedule, asked, expected):
    if schedule:
        assert schedule in _crons()
    output = tmp_path / "output"
    output.write_text("", encoding="utf-8")
    env = {"PATH": os.environ["PATH"], "SCHEDULE": schedule, "SQLITE_ASKED": asked, "GITHUB_OUTPUT": str(output)}

    subprocess.run(["bash", "-euo", "pipefail", "-c", _sqlite_rule()], env=env, check=True)

    assert output.read_text(encoding="utf-8") == f"sqlite={expected}\n"


def test_a_dispatch_can_ask_for_the_fast_lane():
    triggers = _workflow("test.yml")[True]
    option = triggers["workflow_dispatch"]["inputs"]["sqlite_fast_lane"]
    assert option["type"] == "boolean"
    assert option["default"] is False
    step = _nightly_jobs()["freshness"]["steps"][0]
    assert step["env"]["SQLITE_ASKED"] == "${{ inputs.sqlite_fast_lane }}"
    assert step["env"]["SCHEDULE"] == "${{ github.event.schedule }}"


def test_every_nightly_job_has_a_timeout():
    """A hung job bills up to 360 minutes, a ninth of the month (KAN-908)."""

    for name, job in _nightly_jobs().items():
        assert 0 < job.get("timeout-minutes", 0) <= 60, name


def test_the_alert_says_how_a_red_fast_lane_is_proved_fixed():
    body = _nightly_jobs()["alert"]["steps"][0]["run"]
    assert "sqlite_fast_lane" in body


def test_no_docker_build_uploads_a_build_record():
    for name in ("test.yml", "pr.yml"):
        for job in _workflow(name)["jobs"].values():
            for step in job.get("steps", []):
                if step.get("uses", "").startswith("docker/build-push-action@"):
                    assert step["env"]["DOCKER_BUILD_RECORD_UPLOAD"] == "false", name
