"""Check 313 of Finance build slice 1 (ADR-336 (17); FIN1-01, KAN-1183): Finance reads the time
from one clock of its own, which the tests set, and every «today» of it is the Swiss day."""

import datetime as dt

import pytest

from app.finance.ledger import clock


def test_today_is_the_swiss_day():
    # 23:30 UTC on New Year's Eve is already New Year's Day in Zurich (UTC+1 in winter) …
    with clock.set_clock(dt.datetime(2026, 12, 31, 23, 30, tzinfo=dt.UTC)):
        assert clock.today() == dt.date(2027, 1, 1)
    # … and 22:30 UTC on a summer evening already the next day (UTC+2).
    with clock.set_clock(dt.datetime(2026, 6, 30, 22, 30, tzinfo=dt.UTC)):
        assert clock.today() == dt.date(2026, 7, 1)
    with clock.set_clock(dt.datetime(2026, 6, 30, 21, 59, tzinfo=dt.UTC)):
        assert clock.today() == dt.date(2026, 6, 30)


def test_a_test_sets_the_clock_and_gets_the_old_one_back():
    fixed = dt.datetime(2026, 3, 1, 8, 0, tzinfo=dt.timezone(dt.timedelta(hours=1)))
    outer = dt.datetime(2030, 1, 1, tzinfo=dt.UTC)
    with clock.set_clock(outer):
        with clock.set_clock(fixed):
            assert clock.now() == fixed
            assert clock.now().tzinfo == dt.UTC
        assert clock.now() == outer
    # Unset, it is the system's moment.
    before = dt.datetime.now(dt.UTC)
    assert before - dt.timedelta(seconds=5) <= clock.now() <= dt.datetime.now(dt.UTC)


def test_a_moving_clock_is_a_function():
    moments = iter([dt.datetime(2026, 1, 1, tzinfo=dt.UTC), dt.datetime(2026, 1, 2, tzinfo=dt.UTC)])
    with clock.set_clock(lambda: next(moments)):
        assert clock.today() == dt.date(2026, 1, 1)
        assert clock.today() == dt.date(2026, 1, 2)


def test_a_naive_moment_is_refused():
    with pytest.raises(ValueError), clock.set_clock(dt.datetime(2026, 1, 1)):  # noqa: DTZ001 — the naive moment is the point
        pass
    with clock.set_clock(lambda: dt.datetime(2026, 1, 1)), pytest.raises(ValueError):  # noqa: DTZ001
        clock.now()
