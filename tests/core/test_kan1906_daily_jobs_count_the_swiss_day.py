"""KAN-1906 (ADR-533): the daily scheduler's «already ran today» is the Swiss day, the same
calendar the integration expiry notices evaluate (KAN-1795). With the UTC day, a run late in the
UTC day (after Swiss midnight) evaluated the next Swiss day under the UTC day before, and the next
UTC day's run evaluated that Swiss day a second time; the thresholds are exact (30/14/7), so the
calendars must agree for every Swiss day to be evaluated exactly once."""

import datetime as dt

import pytest

from app.core import daily_scheduler
from app.core.daily_scheduler import register_daily_job, reset_failure_episodes, run_due_daily_jobs
from app.integration.services import notifications


@pytest.fixture(autouse=True)
def _isolated_registry(monkeypatch):
    monkeypatch.setattr(daily_scheduler, "_REGISTRY", {})
    reset_failure_episodes()
    yield
    reset_failure_episodes()


@pytest.fixture
def expiry_job_days(monkeypatch):
    """The real expiry-warning job as the daily job, on a clock the test sets: the days it
    evaluated are the days its own `today_in_session_zone` returned."""

    clock = {"now": None}
    evaluated: list[dt.date] = []
    real = notifications.today_in_session_zone

    def _spy(now=None):
        day, zone = real(now)
        evaluated.append(day)
        return day, zone

    monkeypatch.setattr(notifications, "utcnow", lambda: clock["now"])
    monkeypatch.setattr(notifications, "today_in_session_zone", _spy)
    register_daily_job("integration_expiry_warnings", lambda db: notifications.check_and_send_expiry_warnings(db))
    return clock, evaluated


def _run_at(db, clock, at: dt.datetime) -> list[str]:
    clock["now"] = at
    return run_due_daily_jobs(db, now=at)


def _utc(month: int, day: int, hour: int, minute: int) -> dt.datetime:
    return dt.datetime(2026, month, day, hour, minute, tzinfo=dt.UTC)


@pytest.mark.parametrize(
    ("month", "days"),
    [
        (12, (28, 29, 30)),  # winter, CET: 23:30 UTC is 00:30 the next Swiss day
        (7, (13, 14, 15)),  # summer, CEST: 23:30 UTC is 01:30 the next Swiss day
    ],
)
def test_runs_at_23_30_and_00_05_utc_evaluate_every_swiss_day_exactly_once(db_session, expiry_job_days, month, days):
    clock, evaluated = expiry_job_days
    first, second, third = days

    for day in days:
        _run_at(db_session, clock, _utc(month, day, 23, 30))
        _run_at(db_session, clock, _utc(month, day + 1, 0, 5))

    assert evaluated == [
        dt.date(2026, month, first + 1),
        dt.date(2026, month, second + 1),
        dt.date(2026, month, third + 1),
    ], "each Swiss day once, by the run in the first cycle after Swiss midnight"


def test_the_day_marked_done_is_the_swiss_day_the_job_evaluated(db_session, expiry_job_days):
    clock, evaluated = expiry_job_days

    assert _run_at(db_session, clock, _utc(12, 30, 23, 30)) == ["integration_expiry_warnings"]
    # Still the UTC 30th, already the Swiss 31st: that Swiss day is done.
    assert _run_at(db_session, clock, _utc(12, 30, 23, 59)) == []
    assert _run_at(db_session, clock, _utc(12, 31, 22, 59)) == [], "22:59 UTC is still the Swiss 31st"
    assert _run_at(db_session, clock, _utc(12, 31, 23, 0)) == ["integration_expiry_warnings"]
    assert evaluated == [dt.date(2026, 12, 31), dt.date(2027, 1, 1)]


def test_a_cycle_that_crosses_swiss_midnight_marks_a_later_job_for_the_day_it_runs_in(db_session, monkeypatch):
    """A slow job early in a cycle that started at 22:59:30 UTC (23:59:30 Swiss): the next job runs after
    Swiss midnight, evaluates the new Swiss day and must be marked for it, not for the day before."""

    clock = {"now": _utc(12, 30, 22, 59)}
    evaluated: list[dt.date] = []
    monkeypatch.setattr(daily_scheduler, "utcnow", lambda: clock["now"])

    def slow(db):
        clock["now"] = _utc(12, 30, 23, 1)  # its work took two minutes, past Swiss midnight

    register_daily_job("slow", slow)
    register_daily_job("counts_a_day", lambda db: evaluated.append(daily_scheduler.day_in_session_zone(clock["now"])))

    assert run_due_daily_jobs(db_session) == ["slow", "counts_a_day"]
    assert evaluated == [dt.date(2026, 12, 31)]
    # The next cycle, still on the Swiss 31st: «counts_a_day» is done for it; «slow» is due for the 31st.
    assert run_due_daily_jobs(db_session) == ["slow"]
    assert evaluated == [dt.date(2026, 12, 31)]
