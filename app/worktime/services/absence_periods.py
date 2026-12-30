"""An absence's period in its three shapes (KAN-1873): as it is entered, as `app/core/person_day.py`
reckons with it, and as the row, the fact, the history and the audit log keep it."""

import datetime as dt
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from typing import Any

from app.core.errors import UnprocessableEntityError
from app.core.person_day import DayPart, Period, days_of
from app.worktime.models.absence import MAX_SPAN_DAYS, WorktimeAbsence, WorktimeAbsenceChange
from app.worktime.services.weeks import on_the_minute

# What the holiday rules of `platform` answer for lies well around it.
_EARLIEST = dt.date(2000, 1, 1)
_LATEST = dt.date(2199, 12, 31)


@dataclass(frozen=True)
class PeriodEntry:
    """What a person enters. `weekdays` (ISO, 1 is Monday) makes it a weekly series; None: every day."""

    first_day: dt.date
    last_day: dt.date
    weekdays: Sequence[int] | None = None
    excluded_days: Collection[dt.date] = ()
    part: DayPart = DayPart.WHOLE
    starts_at: dt.time | None = None
    ends_at: dt.time | None = None


def _invalid(message: str, field: str) -> UnprocessableEntityError:
    return UnprocessableEntityError(
        message, details={"reason": "worktime_absence_period_invalid", "field": field}
    )


def checked_period(entry: PeriodEntry) -> Period:
    """422 `worktime_absence_period_invalid`, naming the field, for a period that does not hold together."""

    if entry.first_day < _EARLIEST:
        raise _invalid("The first day lies too far back.", "firstDay")
    if entry.last_day < entry.first_day:
        raise _invalid("The last day is not before the first.", "lastDay")
    if entry.last_day > _LATEST or (entry.last_day - entry.first_day).days > MAX_SPAN_DAYS:
        raise _invalid(f"An absence ends at most {MAX_SPAN_DAYS} days after its first day.", "lastDay")
    mask = None
    if entry.weekdays is not None:
        chosen = set(entry.weekdays)
        if not chosen or len(chosen) != len(entry.weekdays) or not chosen <= set(range(1, 8)):
            raise _invalid("A series names its weekdays, 1 (Monday) to 7 (Sunday), each once.", "weekdays")
        mask = sum(1 << (weekday - 1) for weekday in chosen)
    if entry.part is not DayPart.WHOLE and mask is None and entry.first_day != entry.last_day:
        raise _invalid("A part of a day is one day, or a series.", "lastDay")
    if entry.part is DayPart.HOURS:
        if entry.starts_at is None or not on_the_minute(entry.starts_at):
            raise _invalid("Hours need a start, a local time to the minute.", "startsAt")
        if entry.ends_at is None or not on_the_minute(entry.ends_at) or entry.ends_at <= entry.starts_at:
            raise _invalid("Hours need an end after their start, a local time to the minute.", "endsAt")
    elif entry.starts_at is not None or entry.ends_at is not None:
        raise _invalid("Only hours have a start and an end.", "startsAt" if entry.starts_at else "endsAt")

    every = Period(entry.first_day, entry.last_day, mask, frozenset(), entry.part, entry.starts_at, entry.ends_at)
    excluded = frozenset(entry.excluded_days)
    if not all(every.covers(day) for day in excluded):
        raise _invalid("A day taken out is a day of the absence.", "excludedDays")
    period = Period(every.first_day, every.last_day, mask, excluded, every.part, every.starts_at, every.ends_at)
    if not days_of(period, period.first_day, period.last_day):
        raise _invalid("The absence covers no day.", "excludedDays" if excluded else "weekdays")
    return period


def _dates(stored: Sequence[str]) -> frozenset[dt.date]:
    return frozenset(dt.date.fromisoformat(day) for day in stored)


def period_of(row: WorktimeAbsence) -> Period:
    return Period(
        row.first_day, row.last_day, row.weekdays, _dates(row.excluded_days), row.part, row.starts_at, row.ends_at
    )


def asked_period_of(row: WorktimeAbsenceChange) -> Period | None:
    """None: the absence is to fall away."""

    if row.first_day is None or row.last_day is None or row.part is None:
        return None
    return Period(
        row.first_day, row.last_day, row.weekdays, _dates(row.excluded_days or ()), row.part, row.starts_at, row.ends_at
    )


def store_period(row: WorktimeAbsence | WorktimeAbsenceChange, period: Period) -> None:
    row.first_day = period.first_day
    row.last_day = period.last_day
    row.weekdays = period.weekdays
    row.excluded_days = sorted(day.isoformat() for day in period.excluded_days)
    row.part = period.part
    row.starts_at = period.starts_at
    row.ends_at = period.ends_at


def stated_period(period: Period) -> dict[str, Any]:
    """Weekdays as ISO numbers in order, null for every day; local times `HH:MM:SS`."""

    return {
        "firstDay": period.first_day.isoformat(),
        "lastDay": period.last_day.isoformat(),
        "weekdays": (
            [weekday for weekday in range(1, 8) if period.weekdays & 1 << (weekday - 1)]
            if period.weekdays is not None
            else None
        ),
        "excludedDays": sorted(day.isoformat() for day in period.excluded_days),
        "part": period.part.value,
        "startsAt": period.starts_at.strftime("%H:%M:%S") if period.starts_at is not None else None,
        "endsAt": period.ends_at.strftime("%H:%M:%S") if period.ends_at is not None else None,
    }
