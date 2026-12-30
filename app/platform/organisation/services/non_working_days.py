"""The days on which nobody has to work at a location (KAN-1873, PRD Time & Absence FR-Z-27): the
public holidays of its canton and what the Betrieb closed itself. Worktime asks through
`platform.public`, to count the days of an absence.

A day may be listed twice, a public holiday inside Betriebsferien: the caller weighs them, for
Betriebsferien are taken from somebody's holidays and a public holiday is not. Whether the location is
open is another question (`location_open_time`: opening hours, validity), and so is whether it is
still in use: the days of a deactivated location are answered, for an absence in the past.

Every closure is Betriebsferien, a whole day, until KAN-1882 gives closures a kind and a part.

Plain values only (ADR-162). SELECTs only, the same number for any number of locations.
"""

import dataclasses
import datetime as dt
import enum
import uuid
from collections.abc import Collection, Mapping

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.person_day import DayPart
from app.platform.organisation.models.dealership import Location
from app.platform.organisation.models.location_schedule import LocationClosure
from app.platform.organisation.services.holidays import MAX_YEAR, MIN_YEAR, dates_between, holidays_by_calendar

# The longest absence is 731 days (ADR-522); a read may look a year around it.
MAX_RANGE_DAYS = 1100


class NonWorkingKind(enum.StrEnum):
    PUBLIC_HOLIDAY = "public_holiday"
    EXTRA_FREE_DAY = "extra_free_day"
    COMPANY_HOLIDAYS = "company_holidays"


@dataclasses.dataclass(frozen=True)
class NonWorkingDay:
    day: dt.date
    kind: NonWorkingKind
    # Never `HOURS`.
    part: DayPart
    # A public holiday's German name; of a closure the reason, as the dealer typed it.
    name: str
    # A public holiday's name by language (de, fr, it, en); empty for a closure, which has one text.
    names: Mapping[str, str]
    closure_id: uuid.UUID | None


def location_non_working_days(
    db: Session,
    *,
    dealership_id: uuid.UUID,
    location_ids: Collection[uuid.UUID],
    first_day: dt.date,
    last_day: dt.date,
) -> dict[uuid.UUID, tuple[NonWorkingDay, ...]]:
    """Each location's non-working days from `first_day` to `last_day` (both included), by day, a
    public holiday before a closure. A location that is not this Betrieb's is left out. A range that
    runs backwards, is longer than `MAX_RANGE_DAYS` or leaves the holiday rules' years is the caller's
    bug."""

    if last_day < first_day:
        raise ValueError("last_day lies before first_day.")
    if (last_day - first_day).days + 1 > MAX_RANGE_DAYS:
        raise ValueError(f"A range is at most {MAX_RANGE_DAYS} days.")
    if first_day.year < MIN_YEAR or last_day.year > MAX_YEAR:
        raise ValueError(f"The range must lie between {MIN_YEAR} and {MAX_YEAR}.")

    calendar_of: dict[uuid.UUID, uuid.UUID | None] = {
        location_id: calendar_id
        for location_id, calendar_id in db.execute(
            select(Location.id, Location.holiday_calendar_id).where(
                Location.tenant_id == dealership_id, Location.id.in_(set(location_ids))
            )
        )
    }
    if not calendar_of:
        return {}
    found: dict[uuid.UUID, list[NonWorkingDay]] = {location_id: [] for location_id in calendar_of}

    calendars = holidays_by_calendar(db, sorted({cid for cid in calendar_of.values() if cid is not None}))
    holidays_of = {
        calendar_id: [
            NonWorkingDay(
                day=entry.date,
                kind=NonWorkingKind.PUBLIC_HOLIDAY,
                part=DayPart.AFTERNOON if entry.holiday.afternoon_only else DayPart.WHOLE,
                name=entry.holiday.label_de,
                names={
                    "de": entry.holiday.label_de,
                    "fr": entry.holiday.label_fr,
                    "it": entry.holiday.label_it,
                    "en": entry.holiday.label_en,
                },
                closure_id=None,
            )
            for entry in dates_between(holidays, first_day, last_day)
        ]
        for calendar_id, holidays in calendars.items()
    }
    for location_id, calendar in calendar_of.items():
        if calendar is not None:
            found[location_id].extend(holidays_of[calendar])

    closures = db.scalars(
        select(LocationClosure)
        .where(
            LocationClosure.location_id.in_(calendar_of),
            LocationClosure.starts_on <= last_day,
            LocationClosure.ends_on >= first_day,
        )
        .order_by(LocationClosure.starts_on, LocationClosure.id)
    )
    for closure in closures:
        day, until = max(closure.starts_on, first_day), min(closure.ends_on, last_day)
        while day <= until:
            found[closure.location_id].append(
                NonWorkingDay(
                    day=day,
                    kind=NonWorkingKind.COMPANY_HOLIDAYS,
                    part=DayPart.WHOLE,
                    name=closure.reason,
                    names={},
                    closure_id=closure.id,
                )
            )
            day += dt.timedelta(days=1)
    # The sort is stable, so a day keeps its public holiday before its closures.
    return {location_id: tuple(sorted(days, key=lambda day: day.day)) for location_id, days in found.items()}
