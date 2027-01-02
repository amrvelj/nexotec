"""How many days an absence takes (FR-Z-15, FR-Z-27; KAN-1873): worked out on every read, never stored,
for a pattern, a holiday or a break entered later changes it.

- A whole day of work counts 1, a morning or an afternoon 0.5, hours their share of the day's working
  time without the unpaid breaks as they stood on the day. The sum is rounded to a hundredth, half up.
- A day the person does not work counts nothing, a public holiday and an extra free day neither; one
  that is free for half the day takes that half away. Betriebsferien count: they are holidays taken.
- Without a working pattern on one of the days the answer is unknown, not zero.
- The holidays are those of the person's primary location, else of the Betrieb's only one; with neither
  the days are counted without holidays and the hint says so.
"""

import datetime as dt
import uuid
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from enum import StrEnum
from fractions import Fraction

from sqlalchemy.orm import Session

from app.core.person_day import DayPart, Period, days_of, halves, minutes, span_on, subtract
from app.platform.public import (
    NonWorkingDay,
    NonWorkingKind,
    get_only_active_location_id,
    get_primary_location_id,
    location_non_working_days,
)
from app.worktime.services.break_calendar import BreakCalendar, break_calendar, unpaid
from app.worktime.services.person_hours import PersonHours, intervals_of, person_hours
from app.worktime.services.targets import free_halves_of
from app.worktime.services.weeks import day_minutes

# How much platform is asked for at once; it answers at most 1100 days.
_WINDOW = dt.timedelta(days=1000)


class SkipReason(StrEnum):
    NO_WORK = "no_work"
    PUBLIC_HOLIDAY = "public_holiday"
    EXTRA_FREE_DAY = "extra_free_day"
    # A single absence of the person takes the place of the series on this day.
    OTHER_ABSENCE = "other_absence"


class CountHint(StrEnum):
    HOURS_UNKNOWN = "hours_unknown"
    HOLIDAYS_UNKNOWN = "holidays_unknown"


@dataclass(frozen=True)
class Skipped:
    """A day of the absence, or half of one, that does not count."""

    day: dt.date
    cause: SkipReason
    part: DayPart = DayPart.WHOLE
    # Of a holiday or a free day only: its name, and a public holiday's names by language.
    name: str | None = None
    names: Mapping[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class Counted:
    # None: not known (`HOURS_UNKNOWN`).
    days: Decimal | None
    skipped: tuple[Skipped, ...] = ()
    hint: CountHint | None = None


def counted_days(
    db: Session,
    *,
    dealership_id: uuid.UUID,
    user_id: uuid.UUID,
    periods: Sequence[Period],
    singles: Sequence[Period] = (),
) -> list[Counted]:
    """One answer per period, in order. `singles`: the person's live absences that are no series; on
    their days a series among `periods` counts nothing."""

    if not periods:
        return []
    hours = person_hours(db, dealership_id=dealership_id, user_id=user_id)
    primary = get_primary_location_id(db, dealership_id=dealership_id, user_id=user_id)
    location_id = primary or get_only_active_location_id(db, dealership_id=dealership_id)
    free = _free_days(
        db,
        dealership_id=dealership_id,
        location_id=location_id,
        first_day=min(period.first_day for period in periods),
        last_day=max(period.last_day for period in periods),
    )
    # The breaks as the person's target has them (`targets.person_measure`): of the primary location only.
    calendar = break_calendar(db, dealership_id=dealership_id)
    hint = CountHint.HOLIDAYS_UNKNOWN if location_id is None else None
    return [
        _count(period, hours, calendar, primary, free, hint, singles if period.weekdays is not None else ())
        for period in periods
    ]


def counted_for_people(
    db: Session,
    *,
    dealership_id: uuid.UUID,
    hours: Mapping[uuid.UUID, PersonHours],
    primary_location_of: Mapping[uuid.UUID, uuid.UUID | None],
    location_id: uuid.UUID,
    period: Period,
) -> dict[uuid.UUID, Counted]:
    """What one period, no series, takes of each person in `hours`, by the rules of `counted_days`; the
    number of queries does not grow with the people. `location_id`: whose holidays hold for a person
    without a primary location."""

    primaries = {user_id: primary_location_of.get(user_id) for user_id in hours}
    free = {
        place: _free_days(
            db,
            dealership_id=dealership_id,
            location_id=place,
            first_day=period.first_day,
            last_day=period.last_day,
        )
        for place in {primary or location_id for primary in primaries.values()}
    }
    calendar = break_calendar(db, dealership_id=dealership_id)
    return {
        user_id: _count(period, hours[user_id], calendar, primary, free[primary or location_id], None, ())
        for user_id, primary in primaries.items()
    }


def _free_days(
    db: Session,
    *,
    dealership_id: uuid.UUID,
    location_id: uuid.UUID | None,
    first_day: dt.date,
    last_day: dt.date,
) -> dict[dt.date, list[NonWorkingDay]]:
    found: dict[dt.date, list[NonWorkingDay]] = defaultdict(list)
    if location_id is None:
        return found
    start = first_day
    while start <= last_day:
        end = min(start + _WINDOW, last_day)
        days = location_non_working_days(
            db, dealership_id=dealership_id, location_ids=[location_id], first_day=start, last_day=end
        )
        for entry in days.get(location_id, ()):
            if entry.kind is not NonWorkingKind.COMPANY_HOLIDAYS:
                found[entry.day].append(entry)
        start = end + dt.timedelta(days=1)
    return found


def _count(
    period: Period,
    hours: PersonHours,
    calendar: BreakCalendar,
    primary: uuid.UUID | None,
    free: Mapping[dt.date, Sequence[NonWorkingDay]],
    hint: CountHint | None,
    singles: Sequence[Period],
) -> Counted:
    total, skipped = Fraction(0), []
    for day in days_of(period, period.first_day, period.last_day):
        if any(single.covers(day) for single in singles):
            skipped.append(Skipped(day, SkipReason.OTHER_ABSENCE))
            continue
        if not hours.known(day):
            return Counted(None, hint=CountHint.HOURS_UNKNOWN)
        worked = hours.on(day)
        breaks = unpaid(calendar.on(day, primary))
        target = day_minutes(worked, breaks) if worked is not None else 0
        if not target:
            skipped.append(Skipped(day, SkipReason.NO_WORK))
            continue

        free_halves: set[DayPart] = set()
        for entry in free.get(day, ()):
            taken = free_halves_of(entry)
            asked = {period.part} if period.part in (DayPart.MORNING, DayPart.AFTERNOON) else taken
            if (taken & asked) - free_halves:
                skipped.append(Skipped(day, SkipReason(entry.kind.value), entry.part, entry.name, entry.names))
            free_halves |= taken

        if period.part is DayPart.HOURS:
            working = intervals_of(worked)
            morning, afternoon = halves(working)
            off = [(rest.starts_at, rest.ends_at) for rest in breaks if day.isoweekday() in rest.weekdays]
            off += morning if DayPart.MORNING in free_halves else []
            off += afternoon if DayPart.AFTERNOON in free_halves else []
            left = subtract(working, off)
            total += Fraction(minutes(left) - minutes(subtract(left, span_on(period, day, working))), target)
        elif period.part is DayPart.WHOLE:
            total += Fraction(2 - len(free_halves), 2)
        elif period.part not in free_halves:
            total += Fraction(1, 2)
    return Counted(Decimal(int(total * 100 + Fraction(1, 2))) / 100, tuple(skipped), hint)
