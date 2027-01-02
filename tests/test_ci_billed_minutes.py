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
    """The alert waits for every job: none is left out of `alert`'s needs (a red SQLite lane reports on
    its own issue instead, KAN-1092 - tests/test_ci_nightly_schedule.py)."""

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

    job = _nightly_jobs()["postgres-part"]
    assert job["if"] == "${{ needs.freshness.outputs.skip != 'true' }}"
    # KAN-1075: the run records per-test coverage for the session check's map - those options and no
    # other: no path, `-k`, `-m` or `--deselect` narrows it, and no selection plan is handed to it.
    # KAN-1661: only `--part` does, and tests/test_suite_parts.py proves the parts are the whole.
    [run] = [step for step in job["steps"] if step.get("run", "").startswith("pytest ")]
    assert run["run"].split() == ["pytest", "-n", "auto", "-p", "tests.coverage_map_plugin",
                                  "-p", "tests.suite_parts_plugin", "--part", '"$PART"', "--cov=app",
                                  "--cov=scripts", "--cov-context=test", "--cov-report="]
    assert "NEXOTEC_TEST_SELECTION" not in str(run.get("env"))


def _sqlite_rule() -> str:
    """The workflow's own shell rule that decides the fast lane's night, cut from `freshness`: the
    look-up of the last run of the lane, then the decision."""

    script = _nightly_jobs()["freshness"]["steps"][0]["run"]
    lookup = re.search(r"^fast_lane_overdue\(\) \{.*?^\}$", script, re.MULTILINE | re.DOTALL)
    rule = re.search(r'^if \[ "\$SQLITE_ASKED".*?^fi$', script, re.MULTILINE | re.DOTALL)
    assert lookup, "freshness no longer looks up when the fast lane last ran (KAN-908 step 3)"
    assert rule, "freshness no longer decides the SQLite fast lane's night"
    return lookup.group(0) + "\n" + rule.group(0)


def _fake_gh(tmp_path: Path, *, runs: list[int], lane_ran_in: set[int], fails: bool = False) -> Path:
    """A `gh` that answers the two look-ups as `--jq` would have cut them: the ids of the nightly
    runs of the last 7 days, then per run how many fast-lane jobs ran to an end."""

    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    calls = tmp_path / "gh-calls"
    lines = [
        "#!/usr/bin/env bash",
        f'echo "$2" >> "{calls}"',
        "exit 1" if fails else "",
        'case "$2" in',
        "  */workflows/test.yml/runs*) printf '%s\\n' " + " ".join(str(r) for r in runs) + " ;;",
    ]
    for run in runs:
        lines.append(f"  */runs/{run}/jobs*) echo {1 if run in lane_ran_in else 0} ;;")
    lines += ["esac", ""]
    gh = bin_dir / "gh"
    gh.write_text("\n".join(lines), encoding="utf-8")
    gh.chmod(0o755)
    return bin_dir


def _decide(tmp_path: Path, *, schedule: str, asked: str, bin_dir: Path) -> str:
    output = tmp_path / "output"
    output.write_text("", encoding="utf-8")
    env = {
        "PATH": f"{bin_dir}:{os.environ['PATH']}", "SCHEDULE": schedule, "SQLITE_ASKED": asked,
        "GITHUB_OUTPUT": str(output), "REPO": "owner/repo", "BRANCH": "main", "RUN_ID": "999",
    }
    subprocess.run(["bash", "-euo", "pipefail", "-c", _sqlite_rule()], env=env, check=True, capture_output=True)
    return output.read_text(encoding="utf-8")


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
    # The lane ran last Sunday: no catch-up is due.
    bin_dir = _fake_gh(tmp_path, runs=[41, 40], lane_ran_in={40})

    assert _decide(tmp_path, schedule=schedule, asked=asked, bin_dir=bin_dir) == f"sqlite={expected}\n"


@pytest.mark.parametrize(
    ("runs", "lane_ran_in", "fails", "expected"),
    [
        ([41, 40], {40}, False, "false"),  # it ran within the week (green or red)
        ([41, 40], set(), False, "true"),  # Sunday's run was dropped: the lane is a week overdue
        ([], set(), False, "true"),  # no nightly run at all in the week
        ([41], set(), True, "true"),  # the look-up failed: run rather than leave it unrun
    ],
)
def test_a_missed_sunday_is_caught_up_the_next_night(tmp_path, runs, lane_ran_in, fails, expected):
    """KAN-908 step 3: GitHub may drop a scheduled run; the lane must not wait two weeks for it."""

    bin_dir = _fake_gh(tmp_path, runs=runs, lane_ran_in=lane_ran_in, fails=fails)

    assert _decide(tmp_path, schedule="17 2 * * 1-6", asked="", bin_dir=bin_dir) == f"sqlite={expected}\n"


def test_a_dispatch_that_did_not_ask_never_runs_the_lane_by_catch_up(tmp_path):
    """A dispatch on a branch with no nightly run in the week stays a dispatch without the lane."""

    bin_dir = _fake_gh(tmp_path, runs=[], lane_ran_in=set())

    assert _decide(tmp_path, schedule="", asked="false", bin_dir=bin_dir) == "sqlite=false\n"
    assert not (tmp_path / "gh-calls").exists()


def test_the_catch_up_looks_only_at_the_last_seven_days_of_nightly_runs(tmp_path):
    bin_dir = _fake_gh(tmp_path, runs=[41], lane_ran_in={41})
    _decide(tmp_path, schedule="17 2 * * 1-6", asked="", bin_dir=bin_dir)

    asked = (tmp_path / "gh-calls").read_text(encoding="utf-8").splitlines()
    assert asked[0].startswith("repos/owner/repo/actions/workflows/test.yml/runs?branch=main&created=%3E%3D")
    assert asked[1] == "repos/owner/repo/actions/runs/41/jobs?per_page=50"
    step = _nightly_jobs()["freshness"]["steps"][0]
    assert step["env"]["RUN_ID"] == "${{ github.run_id }}"
    assert step["env"]["BRANCH"] == "${{ github.ref_name }}"


def test_a_timed_out_job_raises_the_alert_and_a_run_cancelled_by_hand_does_not():
    """KAN-908 step 3: a job past its `timeout-minutes` ends `cancelled`, which `failure()` misses."""

    alert = _nightly_jobs()["alert"]
    assert alert["if"] == "${{ !cancelled() && (failure() || contains(needs.*.result, 'cancelled')) }}"


def test_the_alert_names_a_timed_out_job(tmp_path):
    body = _nightly_jobs()["alert"]["steps"][0]["run"]
    line = next(line.strip() for line in body.splitlines() if line.strip().startswith("failed=$(jq"))
    needs = '{"static": {"result": "success"}, "postgres": {"result": "cancelled"}, "frontend": {"result": "failure"}}'
    script = f"NEEDS='{needs}'\n{line}\necho \"$failed\""

    out = subprocess.run(["bash", "-euo", "pipefail", "-c", script], check=True, capture_output=True, text=True)

    assert out.stdout.strip() == "postgres (cancelled), frontend"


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


def test_a_red_fast_lane_says_how_it_is_proved_fixed():
    """KAN-1092 (ADR-337): a red lane reports on its own issue, so that issue says it - not the alert."""

    steps = _nightly_jobs()["sqlite-fast-lane"]["steps"]
    report = next(step for step in steps if step.get("name") == "report a red SQLite lane on its own issue")
    assert "sqlite_fast_lane" in report["run"]


def test_no_docker_build_uploads_a_build_record():
    for name in ("test.yml", "pr.yml"):
        for job in _workflow(name)["jobs"].values():
            for step in job.get("steps", []):
                if step.get("uses", "").startswith("docker/build-push-action@"):
                    assert step["env"]["DOCKER_BUILD_RECORD_UPLOAD"] == "false", name
