"""What the planner knows of a person's day, from planning's own copies (KAN-1874; ADR-522 (4), (5)): the working
hours, the fixed breaks of the location, the absences, and the minutes that can be planned. Reads only; no request
of the planner calls worktime.

Plannable is what the hours leave after the breaks that are no working time and the approved absences, each minute
taken off once. A requested absence is listed and takes nothing. Public holidays, free days and the location's
opening times are not taken off: planning has no copy of them (KAN-1769).

Times are local wall-clock times; `app.core.person_day.instants` turns them into the instants of the day.
"""

import datetime as dt
import uuid
from collections.abc import Collection
from dataclasses import dataclass

from sqlalchemy.orm import Session

from app.core.person_day import Interval, minutes, span_on, subtract
from app.planning.models.resource import Resource
from app.planning.services.fixed_breaks import breaks_of, breaks_on
from app.planning.services.person_absences import AbsenceCopy, absences_of
from app.planning.services.person_hours import local_intervals_on, patterns_of


@dataclass(frozen=True)
class BreakTime:
    name: str
    starts_at: dt.time
    ends_at: dt.time
    counts_as_working_time: bool


@dataclass(frozen=True)
class AbsentTime:
    """What one absence, approved or requested, covers of the day; of a whole day all of it."""

    absence: AbsenceCopy
    intervals: tuple[Interval, ...]


@dataclass(frozen=True)
class PersonDay:
    day: dt.date
    # False: no working pattern is in force that day. True without an interval: the person is off.
    hours_known: bool
    intervals: tuple[Interval, ...]
    # All that hold at the location that weekday, also beside the person's own hours.
    breaks: tuple[BreakTime, ...]
    absences: tuple[AbsentTime, ...]
    # None: the hours are unknown.
    plannable_minutes: int | None


def person_days(
    db: Session, *, dealership_id: uuid.UUID, resources: Collection[Resource], first_day: dt.date, last_day: dt.date
) -> dict[uuid.UUID, list[PersonDay]]:
    """Per person among the Betrieb's `resources`, by the resource's id, every day from `first_day` to `last_day`,
    both included. A workplace has no entry."""

    people = {resource.id: (resource.user_id, resource.location_id) for resource in resources if resource.user_id}
    users = {user_id for user_id, _ in people.values()}
    patterns = patterns_of(db, dealership_id=dealership_id, user_ids=users)
    absences = absences_of(db, dealership_id=dealership_id, user_ids=users, first_day=first_day, last_day=last_day)
    breaks = breaks_of(db, dealership_id=dealership_id) if people else []
    days = [first_day + dt.timedelta(days=n) for n in range((last_day - first_day).days + 1)]

    def person_day(user_id: uuid.UUID, location_id: uuid.UUID, day: dt.date) -> PersonDay:
        hours = local_intervals_on(patterns[user_id], day)
        rests = breaks_on(breaks, location_id=location_id, day=day)
        spans = [(absence, span_on(absence.period, day, hours or [])) for absence in absences[user_id]]
        taken = [(rest.starts_at, rest.ends_at) for rest in rests if not rest.counts_as_working_time]
        taken += [interval for absence, span in spans if absence.approved for interval in span]
        return PersonDay(
            day=day,
            hours_known=hours is not None,
            intervals=tuple(hours or ()),
            breaks=tuple(BreakTime(r.name, r.starts_at, r.ends_at, r.counts_as_working_time) for r in rests),
            absences=tuple(AbsentTime(absence, tuple(span)) for absence, span in spans if span),
            plannable_minutes=minutes(subtract(hours, taken)) if hours is not None else None,
        )

    return {
        resource_id: [person_day(user_id, location_id, day) for day in days]
        for resource_id, (user_id, location_id) in people.items()
    }
