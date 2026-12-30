"""One day of one location as the planner page shows it (KAN-809; PL1).

The day is the Europe/Zurich calendar day: `[local midnight, next local
midnight)` as instants, so a day of 23 or 25 hours (the clock change) is what
it is. Its bookings are every booking not released that holds at least one
resource of the location (active or not: a booking on a deactivated resource
carries its «neu einplanen» mark and must stay visible) and overlaps the day.
Its people are every person resource of the location, active or not, each with
the working hours, the breaks and the absences of that date and the minutes that
can be planned, from planning's own copies (KAN-1872, KAN-1874; `person_days.py`).
What the reader is told of an absence: `absence_labels.py`.
A read: it writes nothing and takes no lock.
"""

from __future__ import annotations

import datetime as dt
import uuid
from dataclasses import dataclass
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import NotFoundError
from app.core.person_day import instants
from app.core.relative_dates import session_zone
from app.planning.models.booking import Booking, BookingResource, BookingStatus
from app.planning.models.person_absence import CopiedAbsenceState
from app.planning.models.resource import Resource, ResourceKind
from app.planning.services.absence_labels import AbsenceLabel, label_for
from app.planning.services.booking_records import BookingRecord, records_of
from app.planning.services.person_days import PersonDay, person_days
from app.planning.services.planner_settings import grid_minutes_or_none
from app.planning.services.platform_refs import location_belongs_to


@dataclass(frozen=True)
class WorkInterval:
    starts_at: dt.datetime
    ends_at: dt.datetime


@dataclass(frozen=True)
class BreakInterval(WorkInterval):
    name: str
    counts_as_working_time: bool


@dataclass(frozen=True)
class AbsenceInterval(WorkInterval):
    state: CopiedAbsenceState
    label: AbsenceLabel


@dataclass(frozen=True)
class PersonOnTheDay:
    resource_id: uuid.UUID
    # False: no working pattern is in force that day. True without an interval: the person is off.
    hours_known: bool
    intervals: list[WorkInterval]
    # Empty on a day off.
    breaks: list[BreakInterval]
    absences: list[AbsenceInterval]
    # Hours less unpaid breaks less approved absences; bookings are not taken off. None: the hours are unknown.
    plannable_minutes: int | None


@dataclass(frozen=True)
class PlannerDay:
    date: dt.date
    location_id: uuid.UUID
    starts_at: dt.datetime
    ends_at: dt.datetime
    grid_minutes: int | None
    people: list[PersonOnTheDay]
    bookings: list[BookingRecord]


def day_window(date: dt.date, zone: ZoneInfo | None = None) -> tuple[dt.datetime, dt.datetime]:
    """The local calendar day as UTC instants, half-open."""

    zone = zone or session_zone()
    start = dt.datetime.combine(date, dt.time.min, tzinfo=zone)
    end = dt.datetime.combine(date + dt.timedelta(days=1), dt.time.min, tzinfo=zone)
    return start.astimezone(dt.UTC), end.astimezone(dt.UTC)


def _absences(day: PersonDay, *, plans_the_person: bool) -> list[AbsenceInterval]:
    found: list[AbsenceInterval] = []
    for absent in day.absences:
        label = label_for(absent.absence, plans_the_person=plans_the_person)
        if label is not None:
            found += [
                AbsenceInterval(start, end, absent.absence.state, label)
                for start, end in instants(day.day, absent.intervals)
            ]
    return found


def _breaks(day: PersonDay) -> list[BreakInterval]:
    if day.hours_known and not day.intervals:
        return []
    return [
        BreakInterval(start, end, rest.name, rest.counts_as_working_time)
        for rest in day.breaks
        for start, end in instants(day.day, [(rest.starts_at, rest.ends_at)])
    ]


def _people(
    db: Session, *, dealership_id: uuid.UUID, location_id: uuid.UUID, date: dt.date, plans_people: bool
) -> list[PersonOnTheDay]:
    people = db.scalars(
        select(Resource)
        .where(
            Resource.tenant_id == dealership_id,
            Resource.location_id == location_id,
            Resource.kind == ResourceKind.PERSON,
            Resource.user_id.is_not(None),
        )
        .order_by(Resource.id)
    ).all()
    days = person_days(db, dealership_id=dealership_id, resources=people, first_day=date, last_day=date)
    found: list[PersonOnTheDay] = []
    for person in people:
        [day] = days[person.id]
        found.append(
            PersonOnTheDay(
                resource_id=person.id,
                hours_known=day.hours_known,
                intervals=[WorkInterval(start, end) for start, end in instants(date, day.intervals)],
                breaks=_breaks(day),
                absences=_absences(day, plans_the_person=plans_people and person.is_active),
                plannable_minutes=day.plannable_minutes,
            )
        )
    return found


def planner_day(
    db: Session, *, dealership_id: uuid.UUID, location_id: uuid.UUID, date: dt.date, plans_people: bool
) -> PlannerDay:
    """`plans_people`: whether the reader may know why somebody is away. 404 for a location that is not one of the Betrieb's (another Betrieb's
    reads the same: rule 7)."""

    if not location_belongs_to(db, dealership_id=dealership_id, location_id=location_id):
        raise NotFoundError("Not found.")
    starts_at, ends_at = day_window(date)
    at_location = (
        select(BookingResource.booking_id)
        .join(Resource, (Resource.id == BookingResource.resource_id) & (Resource.tenant_id == BookingResource.tenant_id))
        .where(BookingResource.tenant_id == dealership_id, Resource.location_id == location_id)
    )
    bookings = list(
        db.scalars(
            select(Booking)
            .where(
                Booking.tenant_id == dealership_id,
                Booking.status == BookingStatus.BOOKED,
                Booking.starts_at < ends_at,
                Booking.ends_at > starts_at,
                Booking.id.in_(at_location),
            )
            .order_by(Booking.starts_at, Booking.id)
        )
    )
    return PlannerDay(
        date=date,
        location_id=location_id,
        starts_at=starts_at,
        ends_at=ends_at,
        grid_minutes=grid_minutes_or_none(db, dealership_id=dealership_id, location_id=location_id),
        people=_people(
            db, dealership_id=dealership_id, location_id=location_id, date=date, plans_people=plans_people
        ),
        bookings=records_of(db, bookings),
    )
