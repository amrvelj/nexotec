"""The open time of a location (KAN-1391, AS6-03; build slice 6, decision P-8
as ADR-421 keeps it; Dealer Administration D-A-27): when a site's workshop is
open on each day of a range, for Planning and Aftersales to ask through
`platform.public` (build slice 10's booking page reads the same).

**Which hours.** The opening hours of the department «Service»: the planner's
Werkstatt, Carrosserie and Lackiererei all follow them (P-8). Sales' and
Parts' hours are not read here.

**A day**, from the location's own facts, in this order:

0. the location is deactivated, or the day lies outside its validity
   (`valid_from`, `valid_to`) → closed all day, `location_inactive`;
1. its weekday has no «Service» row → closed all day, `weekly_closed_day`;
2. a closure (Betriebsferien, an extra free day) covers it → closed all
   day, `closure`, with the closure's reason; a free morning closes until
   12:00, a free afternoon from 12:00 (`NOON`);
3. an observed public holiday of the location's holiday calendar falls on it
   → closed all day, `public_holiday`; a half holiday (`afternoon_only`)
   closes only from 12:00 (ADR-457): the morning's open intervals stay, cut
   at 12:00;
4. otherwise open in the weekday's one or two intervals.

Every reason that holds is listed, not only the first (Good Friday inside
Betriebsferien names both), so a warning can say what it is about; the open
intervals are what remains after all of them.

**Times** are the site's wall-clock times (Europe/Zurich, as stored) and are
handed out as aware datetimes in that zone: a day across a clock change (the
Sunday of 28.03.2027) stays 07:30 to 17:00 local, whatever its length in UTC.

**Without «Service» hours** (`has_opening_hours` false) every day reads
closed (`weekly_closed_day`); a consumer reads the flag first and then shows
nothing grey and warns of nothing, only «Öffnungszeiten fehlen» (slice 6,
section 5; check 638).

**Not here:** a single open day a location adds (ruling 387) is KAN-1586
(AS6-26), which adds its rows to this read; nothing else changes then.

Plain values only (ADR-162). Tenant-scoped: a location of another Betrieb, or
none, reads as `None` — the caller answers 404 (rule 7). A SELECT only.
"""

import dataclasses
import datetime as dt
import enum
import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.relative_dates import session_zone
from app.platform.organisation.models.dealership import Location
from app.platform.organisation.models.holiday_calendar import Holiday
from app.platform.organisation.models.location_schedule import (
    ClosureDayPart,
    LocationDepartment,
    LocationOpeningHours,
)
from app.platform.organisation.services.closure_days import ClosureDay, closure_days
from app.platform.organisation.services.holidays import MAX_YEAR, MIN_YEAR, dates_between

# A half public holiday («Nachmittag frei», e.g. 1 May in Solothurn) is closed
# from noon (ADR-457), and a half free day of the Betrieb is one side of it.
NOON = dt.time(12, 0)
# The longest range one read answers; the planner asks at most 56 days (ADR-421).
MAX_RANGE_DAYS = 366


class ClosedReason(str, enum.Enum):
    LOCATION_INACTIVE = "location_inactive"
    WEEKLY_CLOSED_DAY = "weekly_closed_day"
    CLOSURE = "closure"
    PUBLIC_HOLIDAY = "public_holiday"


@dataclasses.dataclass(frozen=True)
class OpenInterval:
    starts_at: dt.datetime  # aware, the site's zone
    ends_at: dt.datetime


@dataclasses.dataclass(frozen=True)
class ClosedPart:
    reason: ClosedReason
    # Half a day: closed from this time on (a free afternoon). With `until_time` None too: all day.
    from_time: dt.time | None
    # The holiday's code (`good_friday`) or the closure's own reason text; None for a weekly closed day.
    label: str | None
    # Half a day: closed until this time (a free morning).
    until_time: dt.time | None = None


@dataclasses.dataclass(frozen=True)
class LocationOpenDay:
    day: dt.date
    open_intervals: tuple[OpenInterval, ...]
    closed: tuple[ClosedPart, ...]

    @property
    def is_open(self) -> bool:
        return bool(self.open_intervals)


@dataclasses.dataclass(frozen=True)
class LocationOpenTime:
    location_id: uuid.UUID
    # False when the location has no «Service» hours at all: the planner reads
    # this first and says «Öffnungszeiten fehlen», greying nothing (check 638).
    has_opening_hours: bool
    days: tuple[LocationOpenDay, ...]


def _location(db: Session, *, dealership_id: uuid.UUID, location_id: uuid.UUID) -> Location | None:
    location = db.get(Location, location_id)
    if location is None or location.tenant_id != dealership_id:
        return None
    return location


def _in_service(location: Location, day: dt.date) -> bool:
    if not location.is_active:
        return False
    if location.valid_from is not None and day < location.valid_from:
        return False
    return location.valid_to is None or day <= location.valid_to


def _intervals(row: LocationOpeningHours) -> list[tuple[dt.time, dt.time]]:
    out = [(row.opens_at, row.closes_at)]
    if row.second_opens_at is not None and row.second_closes_at is not None:
        out.append((row.second_opens_at, row.second_closes_at))
    return out


def _cut_at(intervals: list[tuple[dt.time, dt.time]], until: dt.time) -> list[tuple[dt.time, dt.time]]:
    return [(start, min(end, until)) for start, end in intervals if start < until]


def _from(intervals: list[tuple[dt.time, dt.time]], start_at: dt.time) -> list[tuple[dt.time, dt.time]]:
    return [(max(start, start_at), end) for start, end in intervals if end > start_at]


def location_open_time(
    db: Session,
    *,
    dealership_id: uuid.UUID,
    location_id: uuid.UUID,
    first_day: dt.date,
    last_day: dt.date,
) -> LocationOpenTime | None:
    """Each day from `first_day` to `last_day` (both inclusive) with its open
    intervals and what closes it (the module docstring). `None` for a location
    that is not this Betrieb's. A range that runs backwards, is longer than
    `MAX_RANGE_DAYS` or leaves the holiday rules' years is the caller's bug."""

    if last_day < first_day:
        raise ValueError("last_day lies before first_day.")
    if (last_day - first_day).days + 1 > MAX_RANGE_DAYS:
        raise ValueError(f"A range is at most {MAX_RANGE_DAYS} days.")
    if first_day.year < MIN_YEAR or last_day.year > MAX_YEAR:
        raise ValueError(f"The range must lie between {MIN_YEAR} and {MAX_YEAR}.")
    location = _location(db, dealership_id=dealership_id, location_id=location_id)
    if location is None:
        return None

    hours = {
        row.weekday: row
        for row in db.scalars(
            select(LocationOpeningHours).where(
                LocationOpeningHours.location_id == location.id,
                LocationOpeningHours.department == LocationDepartment.SERVICE,
            )
        )
    }
    closures_by_day: dict[dt.date, list[ClosureDay]] = {}
    for closed_day in closure_days(db, location_ids=[location.id], first_day=first_day, last_day=last_day):
        closures_by_day.setdefault(closed_day.day, []).append(closed_day)
    holidays_on: dict[dt.date, list[Holiday]] = {}
    if location.holiday_calendar_id is not None:
        holidays = list(db.scalars(select(Holiday).where(Holiday.calendar_id == location.holiday_calendar_id)))
        for holiday_date in dates_between(holidays, first_day, last_day):
            holidays_on.setdefault(holiday_date.date, []).append(holiday_date.holiday)

    zone = session_zone()
    days: list[LocationOpenDay] = []
    day = first_day
    while day <= last_day:
        row = hours.get(day.isoweekday())
        intervals = _intervals(row) if row is not None else []
        closed: list[ClosedPart] = []
        if not _in_service(location, day):
            closed.append(ClosedPart(reason=ClosedReason.LOCATION_INACTIVE, from_time=None, label=None))
            intervals = []
        if row is None:
            closed.append(ClosedPart(reason=ClosedReason.WEEKLY_CLOSED_DAY, from_time=None, label=None))
        for entry in closures_by_day.get(day, []):
            from_time = NOON if entry.part is ClosureDayPart.AFTERNOON else None
            until_time = NOON if entry.part is ClosureDayPart.MORNING else None
            closed.append(
                ClosedPart(
                    reason=ClosedReason.CLOSURE,
                    from_time=from_time,
                    label=entry.closure.reason,
                    until_time=until_time,
                )
            )
            if from_time is not None:
                intervals = _cut_at(intervals, from_time)
            elif until_time is not None:
                intervals = _from(intervals, until_time)
            else:
                intervals = []
        for holiday in holidays_on.get(day, []):
            if holiday.afternoon_only:
                closed.append(
                    ClosedPart(reason=ClosedReason.PUBLIC_HOLIDAY, from_time=NOON, label=holiday.code)
                )
                intervals = _cut_at(intervals, NOON)
            else:
                closed.append(ClosedPart(reason=ClosedReason.PUBLIC_HOLIDAY, from_time=None, label=holiday.code))
                intervals = []
        days.append(
            LocationOpenDay(
                day=day,
                open_intervals=tuple(
                    OpenInterval(
                        starts_at=dt.datetime.combine(day, start, tzinfo=zone),
                        ends_at=dt.datetime.combine(day, end, tzinfo=zone),
                    )
                    for start, end in intervals
                ),
                closed=tuple(closed),
            )
        )
        day += dt.timedelta(days=1)
    return LocationOpenTime(location_id=location.id, has_opening_hours=bool(hours), days=tuple(days))
