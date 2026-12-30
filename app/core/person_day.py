"""The arithmetic of one person's day (KAN-1873, ADR-522): which days a period covers, what it takes
of a day, and what is left of the working hours. Worktime counts absences with it and planning judges
bookings with it, so both work out the same.

Pure: no database, no clock, no bounded context.

Times are local wall-clock times (Europe/Zurich) to the minute, and minutes are counted by that clock:
07:30 to 12:00 is 270 minutes on every day of the year. The end of a day, 24:00, is `END_OF_DAY`.
`instants` alone leaves the wall clock, for a comparison with a booking.
"""

import datetime as dt
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from enum import StrEnum

from app.core.relative_dates import session_zone

# Local, the end after the start.
Interval = tuple[dt.time, dt.time]

START_OF_DAY = dt.time.min
END_OF_DAY = dt.time.max
NOON = dt.time(12, 0)

_DAY_MINUTES = 24 * 60
_EVERY_DAY = 0b1111111


def weekday_mask(weekdays: Iterable[int]) -> int:
    """The bit mask, Monday 1 … Sunday 64, of ISO weekdays, each named once. ValueError for anything else."""

    chosen = list(weekdays)
    if not chosen or len(set(chosen)) != len(chosen) or not set(chosen) <= set(range(1, 8)):
        raise ValueError("Weekdays are 1 (Monday) to 7 (Sunday), at least one, each once.")
    return sum(1 << (weekday - 1) for weekday in chosen)


class DayPart(StrEnum):
    WHOLE = "whole"
    MORNING = "morning"
    AFTERNOON = "afternoon"
    HOURS = "hours"


@dataclass(frozen=True)
class Period:
    """From the first to the last day, both included; with `weekdays` a series on those weekdays.
    A shape that cannot be (the owner refuses it before) is a ValueError."""

    first_day: dt.date
    last_day: dt.date
    # A bit mask, Monday 1 … Sunday 64; None is every day.
    weekdays: int | None = None
    excluded_days: frozenset[dt.date] = field(default_factory=frozenset)
    part: DayPart = DayPart.WHOLE
    # Only with `HOURS`, and then both.
    starts_at: dt.time | None = None
    ends_at: dt.time | None = None

    def __post_init__(self) -> None:
        if self.last_day < self.first_day:
            raise ValueError("last_day lies before first_day.")
        if self.weekdays is not None and not 1 <= self.weekdays <= _EVERY_DAY:
            raise ValueError("weekdays is a bit mask from 1 to 127.")
        if self.part is not DayPart.WHOLE and self.weekdays is None and self.first_day != self.last_day:
            raise ValueError("A part of a day covers one day, unless it is a series.")
        if self.part is DayPart.HOURS:
            if self.starts_at is None or self.ends_at is None or self.starts_at >= self.ends_at:
                raise ValueError("Hours need a start and an end after it.")
        elif self.starts_at is not None or self.ends_at is not None:
            raise ValueError("Only hours have a start and an end.")

    def covers(self, day: dt.date) -> bool:
        if not self.first_day <= day <= self.last_day or day in self.excluded_days:
            return False
        return self.weekdays is None or bool(self.weekdays & 1 << day.weekday())


def days_of(period: Period, first: dt.date, last: dt.date) -> list[dt.date]:
    """The days the period covers from `first` to `last`, both included."""

    start, end = max(first, period.first_day), min(last, period.last_day)
    days = (start + dt.timedelta(days=n) for n in range((end - start).days + 1))
    return [day for day in days if period.covers(day)]


def _minute(at: dt.time) -> int:
    return _DAY_MINUTES if at == END_OF_DAY else at.hour * 60 + at.minute


def _time(minute: int) -> dt.time:
    return END_OF_DAY if minute == _DAY_MINUTES else dt.time(*divmod(minute, 60))


def _joined(intervals: Iterable[Interval]) -> list[tuple[int, int]]:
    """In order, in minutes, what overlaps or touches as one."""

    joined: list[tuple[int, int]] = []
    for start, end in sorted((_minute(start), _minute(end)) for start, end in intervals):
        if joined and start <= joined[-1][1]:
            joined[-1] = (joined[-1][0], max(joined[-1][1], end))
        else:
            joined.append((start, end))
    return joined


def halves(intervals: Sequence[Interval]) -> tuple[list[Interval], list[Interval]]:
    """The morning and the afternoon of a day with these working hours: of two intervals the first
    and the second; one is split at 12:00, or at its middle when 12:00 does not lie inside it.
    Without hours the day itself is split at 12:00."""

    hours = sorted(intervals)
    if len(hours) > 1:
        return hours[:1], hours[1:]
    start, end = hours[0] if hours else (START_OF_DAY, END_OF_DAY)
    split = NOON if start < NOON < end else _time((_minute(start) + _minute(end)) // 2)
    return [(start, split)] if start < split else [], [(split, end)]


def span_on(period: Period, day: dt.date, intervals: Sequence[Interval]) -> list[Interval]:
    """What the period takes of `day`, a day with these working hours; [] on a day it does not cover."""

    if not period.covers(day):
        return []
    match period.part:
        case DayPart.WHOLE:
            return [(START_OF_DAY, END_OF_DAY)]
        case DayPart.MORNING:
            return halves(intervals)[0]
        case DayPart.AFTERNOON:
            return halves(intervals)[1]
        case DayPart.HOURS:
            assert period.starts_at is not None and period.ends_at is not None  # Period.__post_init__
            return [(period.starts_at, period.ends_at)]


def subtract(intervals: Iterable[Interval], taken: Iterable[Interval]) -> list[Interval]:
    """What is left of `intervals`, in order. Whatever lies in several of `taken` goes once: a break
    inside an absence is not taken off twice."""

    gone = _joined(taken)
    left: list[Interval] = []
    for start, end in _joined(intervals):
        for gone_start, gone_end in gone:
            if gone_end <= start or gone_start >= end:
                continue
            if start < gone_start:
                left.append((_time(start), _time(gone_start)))
            start = gone_end
        if start < end:
            left.append((_time(start), _time(end)))
    return left


def minutes(intervals: Iterable[Interval]) -> int:
    """By the wall clock; what overlaps counts once."""

    return sum(end - start for start, end in _joined(intervals))


def periods_overlap(
    a: Period, b: Period, intervals_on: Callable[[dt.date], Sequence[Interval]]
) -> dt.date | None:
    """The first day on which both take the same time, or None. `intervals_on` gives the working hours
    of a day, from which its halves follow."""

    for day in days_of(a, b.first_day, b.last_day):
        if not b.covers(day):
            continue
        hours = intervals_on(day)
        span = span_on(a, day, hours)
        if minutes(subtract(span, span_on(b, day, hours))) < minutes(span):
            return day
    return None


def instants(day: dt.date, intervals: Iterable[Interval]) -> list[tuple[dt.datetime, dt.datetime]]:
    """The intervals of `day` as UTC instants; 24:00 is the next midnight. A whole day is 23 hours long
    when the clocks go forward and 25 when they go back; what the change swallows whole is left out."""

    zone = session_zone()

    def instant(at: dt.time) -> dt.datetime:
        local = (day + dt.timedelta(days=1), START_OF_DAY) if at == END_OF_DAY else (day, at)
        return dt.datetime.combine(*local, tzinfo=zone).astimezone(dt.UTC)

    found = [(instant(start), instant(end)) for start, end in intervals]
    return [(start, end) for start, end in found if start < end]
