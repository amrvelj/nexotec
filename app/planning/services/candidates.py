"""Whom a booking at a given time could take (KAN-1874; ADR-522 (4), (5)): the active people of a location who are
neither away, blocked nor outside their working hours then, as the booking itself would be judged
(`booking_rules`). Somebody whose hours are unknown is one, as the booking would not warn either; somebody who has
only asked for an absence is one, with the hint. Overlapping bookings do not count: two jobs of one person at a time
are allowed. A read from planning's own copies; it writes nothing and takes no lock.
"""

import datetime as dt
import uuid
from dataclasses import dataclass

from sqlalchemy.orm import Session

from app.core.errors import NotFoundError, UnprocessableEntityError
from app.core.relative_dates import session_zone
from app.planning.models.resource import ResourceKind
from app.planning.services import booking_rules as rules
from app.planning.services.person_absences import taken_during
from app.planning.services.person_days import person_days
from app.planning.services.person_hours import patterns_of
from app.planning.services.platform_refs import active_locations_among, location_belongs_to
from app.planning.services.resources import list_resources

# Every day asked for is worked out for every person.
MAX_SPAN = dt.timedelta(days=7)


@dataclass(frozen=True)
class CandidatePerson:
    resource_id: uuid.UUID
    label: str
    # An absence asked for and not decided takes some of the time. None: not for this reader.
    requested_absence: bool | None
    # Of the day the time starts on, bookings not taken off. None: the hours are unknown.
    plannable_minutes: int | None


def _checked(starts_at: dt.datetime, ends_at: dt.datetime) -> tuple[dt.datetime, dt.datetime]:
    if starts_at.utcoffset() is None or ends_at.utcoffset() is None:
        message = "The times are instants with a time zone."
    elif not starts_at < ends_at <= starts_at + MAX_SPAN:
        message = f"The time ends after it starts and is at most {MAX_SPAN.days} days long."
    else:
        return starts_at.astimezone(dt.UTC), ends_at.astimezone(dt.UTC)
    raise UnprocessableEntityError(message, details={"reason": "planning_interval_invalid"})


def candidates(
    db: Session,
    *,
    dealership_id: uuid.UUID,
    location_id: uuid.UUID,
    starts_at: dt.datetime,
    ends_at: dt.datetime,
    plans_people: bool,
) -> list[CandidatePerson]:
    """In the planner's order. 404 for a location that is not the Betrieb's; nobody at a deactivated one, where
    nothing can be booked. `plans_people`: whether the reader may know of a request (`absence_labels.py`)."""

    starts_at, ends_at = _checked(starts_at, ends_at)
    if not location_belongs_to(db, dealership_id=dealership_id, location_id=location_id):
        raise NotFoundError("Not found.")
    if not active_locations_among(db, dealership_id=dealership_id, location_ids=[location_id]):
        return []
    people = {
        resource.id: resource
        for resource in list_resources(
            db, dealership_id=dealership_id, location_id=location_id, kind=ResourceKind.PERSON
        )
        if resource.user_id is not None
    }
    zone = session_zone()
    days = person_days(
        db,
        dealership_id=dealership_id,
        resources=people.values(),
        first_day=starts_at.astimezone(zone).date(),
        last_day=ends_at.astimezone(zone).date(),
    )
    patterns = patterns_of(
        db, dealership_id=dealership_id, user_ids={person.user_id for person in people.values() if person.user_id}
    )
    blocked = rules.blocked_during(
        db, dealership_id=dealership_id, resource_ids=people, starts_at=starts_at, ends_at=ends_at
    )

    found = []
    for resource_id, person in people.items():
        assert person.user_id is not None and person.user_label is not None  # a person resource holds both
        taking = [
            absent.absence
            for day in days[resource_id]
            for absent in day.absences
            if taken_during(day.day, absent.intervals, starts_at, ends_at)
        ]
        if (
            resource_id in blocked
            or any(absence.approved for absence in taking)
            or rules.outside_working_hours(patterns[person.user_id], starts_at, ends_at)
        ):
            continue
        found.append(
            CandidatePerson(
                resource_id=resource_id,
                label=person.user_label,
                requested_absence=bool(taking) if plans_people else None,
                plannable_minutes=days[resource_id][0].plannable_minutes,
            )
        )
    return found
