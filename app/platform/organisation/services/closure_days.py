"""Which days a location's closures are (KAN-1882): the one reading, for its open time
(`location_open_time`), the closed days a channel publishes (`location_channel_facts`) and the days
nobody has to work (`non_working_days`).

A yearly free day counts from the year entered on, 29 February in leap years only.
"""

import calendar
import dataclasses
import datetime as dt
import uuid
from collections.abc import Collection, Iterable, Iterator

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.platform.organisation.models.dealership import Location
from app.platform.organisation.models.location_schedule import ClosureDayPart, ClosureKind, LocationClosure


@dataclasses.dataclass(frozen=True)
class ClosureDay:
    day: dt.date
    part: ClosureDayPart
    kind: ClosureKind
    closure: LocationClosure


@dataclasses.dataclass(frozen=True)
class CompanyHolidays:
    """Betriebsferien, both days included; the name is the reason the dealer typed."""

    closure_id: uuid.UUID
    location_id: uuid.UUID
    name: str
    first_day: dt.date
    last_day: dt.date
    # False: Betriebsferien that became an extra free day, read only with `or_free_day` (KAN-1918).
    is_company_holidays: bool = True


def shape_error(
    *, kind: ClosureKind, day_part: ClosureDayPart, every_year: bool, starts_on: dt.date, ends_on: dt.date
) -> str | None:
    """The field that does not fit the others, by its API name; None when the closure is sound.
    Betriebsferien are whole days and never yearly; half a day or a yearly one is a single day."""

    if kind is ClosureKind.COMPANY_HOLIDAYS:
        if day_part is not ClosureDayPart.WHOLE:
            return "dayPart"
        if every_year:
            return "everyYear"
    if (day_part is not ClosureDayPart.WHOLE or every_year) and starts_on != ends_on:
        return "endsOn"
    return None


def _dates(closure: LocationClosure, first_day: dt.date, last_day: dt.date) -> Iterator[dt.date]:
    if not closure.every_year:
        day, until = max(closure.starts_on, first_day), min(closure.ends_on, last_day)
        while day <= until:
            yield day
            day += dt.timedelta(days=1)
        return
    month, of_month = closure.starts_on.month, closure.starts_on.day
    for year in range(max(closure.starts_on.year, first_day.year), last_day.year + 1):
        if (month, of_month) == (2, 29) and not calendar.isleap(year):
            continue
        day = dt.date(year, month, of_month)
        if first_day <= day <= last_day:
            yield day


def closures_on(closures: Iterable[LocationClosure], first_day: dt.date, last_day: dt.date) -> list[ClosureDay]:
    """The days from `first_day` to `last_day` (both included) the closures cover, by day; on one day
    in the order given. Pure; reads nothing."""

    days = [
        ClosureDay(day=day, part=closure.day_part, kind=closure.kind, closure=closure)
        for closure in closures
        for day in _dates(closure, first_day, last_day)
    ]
    return sorted(days, key=lambda entry: entry.day)


def closure_days(
    db: Session, *, location_ids: Collection[uuid.UUID], first_day: dt.date, last_day: dt.date
) -> list[ClosureDay]:
    """`closures_on` for the closures of these locations. The caller has checked whose they are."""

    closures = db.scalars(
        select(LocationClosure)
        .where(
            LocationClosure.location_id.in_(location_ids),
            LocationClosure.starts_on <= last_day,
            or_(LocationClosure.every_year.is_(True), LocationClosure.ends_on >= first_day),
        )
        .order_by(LocationClosure.starts_on, LocationClosure.id)
    )
    return closures_on(closures, first_day, last_day)


def get_company_holidays(
    db: Session, *, dealership_id: uuid.UUID, closure_id: uuid.UUID, or_free_day: bool = False
) -> CompanyHolidays | None:
    """One closure of this Betrieb that is Betriebsferien, for entering people's holidays from it. None:
    no such closure here, or an extra free day, which takes nobody's holidays. With `or_free_day` a free day
    is read too (`is_company_holidays` False): the holidays entered while it was Betriebsferien may still
    stand (KAN-1918). A SELECT only."""

    stmt = (
        select(LocationClosure)
        .join(Location, Location.id == LocationClosure.location_id)
        .where(LocationClosure.id == closure_id, Location.tenant_id == dealership_id)
    )
    if not or_free_day:
        stmt = stmt.where(LocationClosure.kind == ClosureKind.COMPANY_HOLIDAYS)
    closure = db.scalar(stmt)
    if closure is None:
        return None
    return CompanyHolidays(
        closure_id=closure.id,
        location_id=closure.location_id,
        name=closure.reason,
        first_day=closure.starts_on,
        last_day=closure.ends_on,
        is_company_holidays=closure.kind == ClosureKind.COMPANY_HOLIDAYS,
    )
