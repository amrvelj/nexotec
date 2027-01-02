"""KAN-1876: time between instants. No rounding, each minute once, and right on the two days the clocks change."""

import datetime as dt
from zoneinfo import ZoneInfo

import pytest

from app.worktime.services.clock import to_the_minute
from app.worktime.services.intervals import intersect, minutes, subtract, union

ZURICH = ZoneInfo("Europe/Zurich")
DAY = dt.date(2027, 1, 7)


def at(clock: str, day: dt.date = DAY) -> dt.datetime:
    return dt.datetime.combine(day, dt.time.fromisoformat(clock), tzinfo=ZURICH)


def spans(*texts: str, day: dt.date = DAY):
    return [tuple(at(clock, day) for clock in text.split("-")) for text in texts]


def test_marcos_day():
    """07:28 to 12:02 and 12:58 to 17:05 less the Znüni 09:00 to 09:20 is 8:21; come at 09:10, it takes ten minutes."""

    day, znueni = spans("07:28-12:02", "12:58-17:05"), spans("09:00-09:20")
    assert minutes(day) == 8 * 60 + 41
    assert minutes(subtract(day, znueni)) == 8 * 60 + 21
    assert minutes(intersect(spans("09:10-12:02"), znueni)) == 10
    assert intersect(spans("07:28-09:00", "09:20-12:02"), znueni) == []


def test_a_minute_covered_twice_counts_once_and_what_touches_is_one():
    assert union(spans("13:00-15:00", "08:00-10:00", "09:00-11:00", "11:00-12:00", "09:30-09:40")) == spans(
        "08:00-12:00", "13:00-15:00"
    )
    assert minutes(spans("08:00-10:00", "09:00-11:00")) == 180


def test_what_is_taken_leaves_the_rest_on_both_sides():
    assert subtract(spans("08:00-12:00", "13:00-17:00"), spans("07:00-08:30", "10:00-10:15", "11:45-13:15", "17:00-18:00")) == (
        spans("08:30-10:00", "10:15-11:45", "13:15-17:00")
    )
    assert subtract(spans("08:00-12:00"), spans("07:00-13:00")) == []


def test_a_span_without_length_counts_nothing_and_stands_in_nobodys_way():
    nothing = spans("08:00-08:00")
    assert union(nothing) == [] and minutes(nothing) == 0
    assert intersect(nothing, spans("07:00-12:00")) == []
    assert subtract(spans("07:00-12:00"), nothing) == spans("07:00-12:00")


@pytest.mark.parametrize(
    ("day", "hours"), [(dt.date(2027, 3, 28), 2), (dt.date(2027, 3, 29), 3), (dt.date(2027, 10, 31), 4)]
)
def test_the_days_the_clocks_change_last_as_long_as_they_do(day, hours):
    assert minutes(spans("01:00-04:00", day=day)) == hours * 60
    assert minutes(subtract(spans("01:00-05:00", day=day), spans("04:00-05:00", day=day))) == hours * 60


def test_seconds_are_cut_and_never_rounded():
    for clock in ("07:28:00", "07:28:45", "07:28:59.999999"):
        assert to_the_minute(at(clock)) == at("07:28")
