"""The arithmetic of a working week (KAN-1872): what a valid week is, which week of a two-week
rhythm a day lies in, and how many minutes a day and a week hold once the unpaid breaks are taken
off. Pure: no database, no clock.

Times are local wall-clock times (Europe/Zurich) to the minute, so 07:30 to 12:00 is always 4:30.
"""

import datetime as dt
from collections.abc import Sequence
from dataclasses import dataclass
from fractions import Fraction

from app.core.errors import UnprocessableEntityError


@dataclass(frozen=True)
class DayHours:
    week: int
    weekday: int
    starts_at: dt.time
    ends_at: dt.time
    second_starts_at: dt.time | None = None
    second_ends_at: dt.time | None = None


@dataclass(frozen=True)
class UnpaidBreak:
    name: str
    weekdays: frozenset[int]
    starts_at: dt.time
    ends_at: dt.time


def on_the_minute(value: dt.time | None) -> bool:
    return value is None or (value.tzinfo is None and value.second == 0 and value.microsecond == 0)


def minutes_of(value: dt.time) -> int:
    return value.hour * 60 + value.minute


def _invalid(message: str, day: DayHours) -> UnprocessableEntityError:
    return UnprocessableEntityError(
        message, details={"reason": "worktime_pattern_invalid", "week": day.week, "weekday": day.weekday}
    )


def check_days(days: Sequence[DayHours], *, two_weeks: bool) -> list[DayHours]:
    """The days in order, or 422 `worktime_pattern_invalid` naming the day that does not hold together."""

    seen: set[tuple[int, int]] = set()
    for day in days:
        if day.week not in ((1, 2) if two_weeks else (1,)):
            raise _invalid("A day belongs to week 1, or to week 2 of a two-week rhythm.", day)
        if not 1 <= day.weekday <= 7:
            raise _invalid("A weekday is 1 (Monday) to 7 (Sunday).", day)
        if (day.week, day.weekday) in seen:
            raise _invalid("A weekday is listed twice.", day)
        seen.add((day.week, day.weekday))
        if not all(map(on_the_minute, (day.starts_at, day.ends_at, day.second_starts_at, day.second_ends_at))):
            raise _invalid("Working hours are local times to the minute.", day)
        if day.starts_at >= day.ends_at:
            raise _invalid("The working time ends after it starts.", day)
        if (day.second_starts_at is None) != (day.second_ends_at is None):
            raise _invalid("The second interval needs its start and its end.", day)
        if day.second_starts_at is not None and day.second_ends_at is not None:
            if day.second_starts_at <= day.ends_at:
                raise _invalid("The second interval starts after the first one ends.", day)
            if day.second_starts_at >= day.second_ends_at:
                raise _invalid("The second interval ends after it starts.", day)
    return sorted(days, key=lambda day: (day.week, day.weekday))


def monday_of(day: dt.date) -> dt.date:
    return day - dt.timedelta(days=day.weekday())


def week_of(valid_from: dt.date, day: dt.date) -> int:
    """1 or 2: the week of a two-week rhythm `day` lies in. Week 1 is the Monday week holding
    `valid_from`; counted in days, so the turn of a year with 53 weeks changes nothing."""

    return 1 + ((monday_of(day) - monday_of(valid_from)).days // 7) % 2


def _intervals(day: DayHours) -> list[tuple[int, int]]:
    found = [(minutes_of(day.starts_at), minutes_of(day.ends_at))]
    if day.second_starts_at is not None and day.second_ends_at is not None:
        found.append((minutes_of(day.second_starts_at), minutes_of(day.second_ends_at)))
    return found


def _joined(intervals: Sequence[tuple[int, int]]) -> list[tuple[int, int]]:
    """Overlapping breaks count once."""

    joined: list[tuple[int, int]] = []
    for start, end in sorted(intervals):
        if joined and start <= joined[-1][1]:
            joined[-1] = (joined[-1][0], max(joined[-1][1], end))
        else:
            joined.append((start, end))
    return joined


def day_minutes(day: DayHours, breaks: Sequence[UnpaidBreak]) -> int:
    """The working time of the day less the unpaid breaks, as far as they lie within it: a break
    over the midday gap takes nothing off."""

    working = _intervals(day)
    unpaid = _joined(
        [(minutes_of(b.starts_at), minutes_of(b.ends_at)) for b in breaks if day.weekday in b.weekdays]
    )
    taken_off = sum(max(0, min(end, b_end) - max(start, b_start)) for start, end in working for b_start, b_end in unpaid)
    return sum(end - start for start, end in working) - taken_off


def week_minutes(days: Sequence[DayHours], *, two_weeks: bool, breaks: Sequence[UnpaidBreak]) -> Fraction:
    """The minutes of a week, of a two-week rhythm the average of both. Exact, for a share is
    worked out from it; `shown_minutes` rounds what a person reads."""

    return Fraction(sum(day_minutes(day, breaks) for day in days), 2 if two_weeks else 1)


def shown_minutes(minutes: Fraction) -> int:
    """To the whole minute, half a minute up."""

    return int(minutes + Fraction(1, 2))
