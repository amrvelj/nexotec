"""KAN-1092 (ADR-337): the nightly run says how late GitHub started it, a night GitHub skipped is
reported on its own issue, and the SQLite fast lane no longer turns a night red.

Measured 2026-11-11 to 12-09: GitHub created the scheduled run between 6¾ and 17 hours after
02:17 UTC on 26 of 27 nights and created none for 2 and 3 Dec; six of twenty nights were red for the SQLite
lane alone, which never verifies (ADR-011). These tests run the workflow's own shell against a
fake `gh`, as tests/test_ci_billed_minutes.py does.
"""

import os
import subprocess
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent


def _jobs() -> dict:
    return yaml.safe_load((ROOT / ".github" / "workflows" / "test.yml").read_text(encoding="utf-8"))["jobs"]


def _step(job: str, name: str) -> dict:
    return next(step for step in _jobs()[job]["steps"] if step.get("name") == name)


def _watch() -> dict:
    return _step("freshness", "report a late start and a night with no run")


def _fake_gh(tmp_path: Path, *, previous: str | None, fails: bool = False) -> Path:
    """A `gh` that answers the look-up of the previous scheduled run as `--jq` would have cut it,
    finds no open issue, and records every call."""

    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    calls = tmp_path / "gh-calls"
    lines = [
        "#!/usr/bin/env bash",
        f'{{ printf "%s" "$*" | tr "\\n" " "; echo; }} >> "{calls}"',
        'case "$2" in',
        "  */workflows/test.yml/runs*) " + ("exit 1" if fails else f"echo '{previous or ''}'") + " ;;",
        "esac",
        "",
    ]
    gh = bin_dir / "gh"
    gh.write_text("\n".join(lines), encoding="utf-8")
    gh.chmod(0o755)
    return bin_dir


def _run_watch(tmp_path: Path, *, now: str, previous: str | None, fails: bool = False):
    bin_dir = _fake_gh(tmp_path, previous=previous, fails=fails)
    env = {
        "PATH": f"{bin_dir}:{os.environ['PATH']}", "NOW": now, "REPO": "owner/repo", "BRANCH": "main",
        "RUN_ID": "999", "RUN_URL": "https://example.invalid/run/999", "GITHUB_STEP_SUMMARY": str(tmp_path / "summary"),
    }
    result = subprocess.run(["bash", "-c", _watch()["run"]], env=env, capture_output=True, text=True, check=False)
    calls_file = tmp_path / "gh-calls"
    calls = calls_file.read_text(encoding="utf-8").splitlines() if calls_file.exists() else []
    return result, calls


def _opened_issue(calls: list[str]) -> list[str]:
    return [call for call in calls if call.startswith("api repos/owner/repo/issues -f title=")]


def test_the_watch_runs_on_scheduled_nights_only_and_never_fails_the_night():
    watch = _watch()
    assert watch["if"] == "${{ github.event_name == 'schedule' }}"
    assert watch["continue-on-error"] is True
    # A hung look-up ends the step, not the job (whose own timeout would cancel the night).
    assert watch["timeout-minutes"] < _jobs()["freshness"]["timeout-minutes"]
    # It comes after the look-up whose outputs every other job reads.
    assert _jobs()["freshness"]["steps"][0]["id"] == "look"
    assert _jobs()["freshness"]["permissions"]["issues"] == "write"


def test_a_late_start_is_reported_in_minutes(tmp_path):
    result, calls = _run_watch(tmp_path, now="2026-12-09T15:02:52Z", previous="2026-12-08T13:24:49Z")

    assert result.returncode == 0, result.stderr
    assert "Planned for 2026-12-09 02:17 UTC; started 765 minutes late." in result.stdout
    assert "::warning::The nightly run started 765 minutes after 02:17 UTC" in result.stdout
    assert "Planned for 2026-12-09" in (tmp_path / "summary").read_text(encoding="utf-8")
    assert "missed=0" in result.stdout
    assert _opened_issue(calls) == []


def test_a_start_within_the_hour_raises_no_warning(tmp_path):
    result, _ = _run_watch(tmp_path, now="2026-12-04T02:40:00Z", previous="2026-12-03T02:30:00Z")

    assert "started 23 minutes late" in result.stdout
    assert "::warning::" not in result.stdout


def test_a_start_one_minute_past_the_hour_warns(tmp_path):
    """4 Dec, the one night measured near its time, started 61 minutes after 02:17."""

    result, _ = _run_watch(tmp_path, now="2026-12-04T03:18:31Z", previous="2026-12-03T02:30:00Z")

    assert "started 61 minutes late" in result.stdout
    assert "::warning::" in result.stdout


def test_a_night_with_no_run_opens_the_nightly_missed_issue(tmp_path):
    """4 Dec's run followed 1 Dec's: GitHub created none for 2 and 3 Dec."""

    result, calls = _run_watch(tmp_path, now="2026-12-04T03:18:31Z", previous="2026-12-01T19:29:42Z")

    assert result.returncode == 0, result.stderr
    assert "missed=2" in result.stdout
    [opened] = _opened_issue(calls)
    assert "Nightly run missed: 2 night(s) between 2026-12-01 and 2026-12-04" in opened
    assert "labels[]=nightly-missed" in opened


def test_a_run_late_into_the_afternoon_still_counts_for_its_own_night(tmp_path):
    """A run created at 13:24 for 8 Dec and one at 03:00 on 9 Dec are consecutive nights."""

    result, calls = _run_watch(tmp_path, now="2026-12-09T03:00:00Z", previous="2026-12-08T13:24:49Z")

    assert "missed=0" in result.stdout
    assert _opened_issue(calls) == []


def test_a_run_before_02_17_belongs_to_the_previous_night(tmp_path):
    result, calls = _run_watch(tmp_path, now="2026-12-10T01:30:00Z", previous="2026-12-08T13:24:49Z")

    assert "Planned for 2026-12-09 02:17 UTC" in result.stdout
    assert "missed=0" in result.stdout
    assert _opened_issue(calls) == []


def test_a_failed_look_up_warns_and_opens_nothing(tmp_path):
    result, calls = _run_watch(tmp_path, now="2026-12-09T03:00:00Z", previous=None, fails=True)

    assert result.returncode == 0, result.stderr
    assert "Could not look up the previous scheduled run" in result.stdout
    assert _opened_issue(calls) == []


def test_the_first_scheduled_run_ever_opens_nothing(tmp_path):
    result, calls = _run_watch(tmp_path, now="2026-12-09T03:00:00Z", previous=None)

    assert result.returncode == 0, result.stderr
    assert _opened_issue(calls) == []


def test_a_red_sqlite_lane_reports_on_its_own_issue_and_does_not_fail_its_job():
    lane = _step("sqlite-fast-lane", "pytest on SQLite (fails on any failure)")
    assert lane["id"] == "lane"
    assert lane["continue-on-error"] is True
    # A hang ends as a failed step, which is reported, not as a cancelled job, which is not.
    assert lane["timeout-minutes"] < _jobs()["sqlite-fast-lane"]["timeout-minutes"]

    report = _step("sqlite-fast-lane", "report a red SQLite lane on its own issue")
    # Any outcome but success - a failed pytest, or a setup step that failed so pytest was skipped.
    assert report["if"] == "${{ !cancelled() && steps.lane.outcome != 'success' }}"
    assert "labels[]=sqlite-lane-red" in report["run"]
    assert "::warning::" in report["run"]
    # How a fix is proved, since the lane runs once a week (KAN-908).
    assert "sqlite_fast_lane" in report["run"]
    assert _jobs()["sqlite-fast-lane"]["permissions"]["issues"] == "write"


def _alert_decision(tmp_path: Path, needs: str) -> subprocess.CompletedProcess:
    """The alert's script up to its first `gh` call, with `gh` refusing to run."""

    script = _jobs()["alert"]["steps"][0]["run"]
    head = script.split('gh api "repos/${REPO}/labels"')[0]
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "gh").write_text("#!/usr/bin/env bash\nexit 99\n", encoding="utf-8")
    (bin_dir / "gh").chmod(0o755)
    env = {"PATH": f"{bin_dir}:{os.environ['PATH']}", "NEEDS": needs, "GITHUB_REF_NAME": "main",
           "GITHUB_SHA": "abc", "RUN_URL": "u", "REPO": "owner/repo"}
    return subprocess.run(["bash", "-euo", "pipefail", "-c", head + '\necho "FAILED=$failed"\necho "TITLE=$title"\necho "$body"'],
                          env=env, capture_output=True, text=True, check=False)


def test_a_night_red_only_for_the_sqlite_lane_opens_no_nightly_red_issue(tmp_path):
    """A failed lane has reported on its own issue (its report step runs on any outcome but a cancel)."""

    out = _alert_decision(tmp_path, '{"postgres": {"result": "success"}, "sqlite-fast-lane": {"result": "failure"}}')

    assert out.returncode == 0, out.stderr
    assert "Only the SQLite fast lane is red" in out.stdout
    assert "FAILED=" not in out.stdout


def test_a_timed_out_sqlite_lane_is_not_silent(tmp_path):
    """A lane cancelled by its job timeout never reached its report step: nightly-red names it."""

    out = _alert_decision(tmp_path, '{"postgres": {"result": "success"}, "sqlite-fast-lane": {"result": "cancelled"}}')

    assert out.returncode == 0, out.stderr
    assert "FAILED=sqlite-fast-lane (cancelled)" in out.stdout


def test_a_verifying_lane_still_opens_the_nightly_red_issue(tmp_path):
    needs = '{"postgres": {"result": "failure"}, "sqlite-fast-lane": {"result": "failure"}}'

    out = _alert_decision(tmp_path, needs)

    assert out.returncode == 0, out.stderr
    assert "FAILED=postgres" in out.stdout


def test_a_night_at_its_time_limit_is_cancelled_and_not_red(tmp_path):
    """KAN-1661: the night of 30 December 2026 reached a job's limit with no test failed, and read as red."""

    out = _alert_decision(tmp_path, '{"postgres-part": {"result": "cancelled"}, "postgres": {"result": "skipped"}}')

    assert out.returncode == 0, out.stderr
    title = next(line for line in out.stdout.splitlines() if line.startswith("TITLE="))
    assert title.startswith("TITLE=Nightly CI cancelled ") and title.endswith(": postgres-part (cancelled)")
    assert "red" not in title
    assert "was cancelled: postgres-part (cancelled)" in out.stdout and " failed: " not in out.stdout


def test_a_night_with_a_failed_job_stays_red_beside_a_cancelled_one(tmp_path):
    out = _alert_decision(tmp_path, '{"postgres-part": {"result": "cancelled"}, "static": {"result": "failure"}}')

    assert out.returncode == 0, out.stderr
    assert ": postgres-part (cancelled), static" in out.stdout
    assert "TITLE=Nightly CI red " in out.stdout
