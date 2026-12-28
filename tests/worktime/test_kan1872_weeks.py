"""KAN-1872: the arithmetic of a working week: what a valid week is, which week of a two-week
rhythm a day lies in, and the minutes left once the unpaid breaks are taken off. No database."""

import datetime as dt
from fractions import Fraction

import pytest

from app.core.errors import UnprocessableEntityError
from app.worktime.services.weeks import (
    DayHours,
    UnpaidBreak,
    check_days,
    day_minutes,
    shown_minutes,
    week_minutes,
    week_of,
)


def _t(value: str) -> dt.time:
    return dt.time.fromisoformat(value)


def _day(weekday: int, *times: str, week: int = 1) -> DayHours:
    return DayHours(week, weekday, *map(_t, times or ("07:30", "12:00", "13:00", "17:00")))


def _break(start: str, end: str, weekdays=(1, 2, 3, 4, 5)) -> UnpaidBreak:
    return UnpaidBreak("Pause", frozenset(weekdays), _t(start), _t(end))


ZNUENI = _break("09:00", "09:20")


def test_four_days_less_the_znueni_are_32_40_and_exactly_80_percent_of_five():
    four = week_minutes([_day(n) for n in range(1, 5)], two_weeks=False, breaks=[ZNUENI])
    five = week_minutes([_day(n) for n in range(1, 6)], two_weeks=False, breaks=[ZNUENI])
    assert (four, five) == (32 * 60 + 40, 40 * 60 + 50)
    assert four / five == Fraction(80, 100)


@pytest.mark.parametrize(
    ("breaks", "taken_off"),
    [
        ([], 0),
        ([ZNUENI], 20),
        ([_break("12:00", "13:00")], 0),  # the midday gap is no working time
        ([_break("11:45", "13:15")], 30),  # as far as it lies within the hours, on both sides
        ([_break("07:00", "07:45")], 15),
        ([_break("09:00", "09:20"), _break("09:10", "09:30")], 30),  # overlapping: once
        ([_break("09:00", "09:30"), _break("09:10", "09:20")], 30),  # one inside the other
        ([_break("09:00", "09:20"), _break("15:00", "15:10")], 30),
        ([_break("09:00", "09:20", weekdays=(6,))], 0),  # not on a Monday
    ],
)
def test_only_the_break_within_the_hours_is_taken_off_and_once(breaks, taken_off):
    assert day_minutes(_day(1), breaks) == 8 * 60 + 30 - taken_off


def test_a_two_week_rhythm_is_the_average_of_both_weeks_rounded_only_for_reading():
    days = [_day(1, "08:00", "12:00"), _day(1, "08:00", "12:01", week=2)]
    minutes = week_minutes(days, two_weeks=True, breaks=[])
    assert minutes == Fraction(481, 2)
    assert shown_minutes(minutes) == 241
    assert week_minutes([], two_weeks=False, breaks=[ZNUENI]) == 0


@pytest.mark.parametrize(
    ("day", "week"),
    [
        ("2026-12-28", 1),  # the Monday of the week that holds the first day
        ("2027-01-01", 1),
        ("2027-01-03", 1),
        ("2027-01-04", 2),  # week 53 of 2026 is followed by week 1 of 2027: still every other week
        ("2027-01-11", 1),
        ("2027-04-01", 2),  # over the change to summer time
        ("2026-12-21", 2),
    ],
)
def test_week_one_holds_the_first_day_and_the_weeks_alternate(day, week):
    assert week_of(dt.date(2027, 1, 1), dt.date.fromisoformat(day)) == week


@pytest.mark.parametrize(
    "days",
    [
        [_day(0)],
        [_day(8)],
        [_day(1), _day(1)],
        [_day(1, week=2)],
        [_day(1, "12:00", "08:00")],
        [_day(1, "08:00", "08:00")],
        [_day(1, "08:00", "12:00", "13:00")],
        [_day(1, "08:00", "12:00", "12:00", "17:00")],
        [_day(1, "08:00", "12:00", "11:00", "17:00")],
        [_day(1, "08:00", "12:00", "17:00", "13:00")],
        [_day(1, "08:00:30", "12:00")],
        [_day(1, "08:00+01:00", "12:00+01:00")],
    ],
)
def test_a_week_that_does_not_hold_together_names_the_day(days):
    with pytest.raises(UnprocessableEntityError) as refused:
        check_days(days, two_weeks=False)
    assert refused.value.details == {
        "reason": "worktime_pattern_invalid", "week": days[-1].week, "weekday": days[-1].weekday
    }


def test_a_valid_week_comes_back_in_order_and_an_empty_one_is_valid():
    second = _day(1, week=2)
    assert check_days([second, _day(5), _day(1)], two_weeks=True) == [_day(1), _day(5), second]
    assert check_days([], two_weeks=False) == []
    with pytest.raises(UnprocessableEntityError):
        check_days([_day(1, week=3)], two_weeks=True)
