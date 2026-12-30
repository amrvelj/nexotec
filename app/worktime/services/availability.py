"""When people work, rest and are away, day by day (KAN-1874; ADR-522 (4)): the owner's answer to what a planner
works out from its copy of worktime's facts, in the same shape. A read, for a nightly comparison; no request calls it.

Plannable is what the working hours leave after the breaks that are no working time and the approved absences, each
minute once. Public holidays, free days and Betriebsferien are not taken off: no fact of worktime states them.
"""

import datetime as dt
import uuid
from collections.abc import Collection, Mapping
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.person_day import Interval, Period, minutes, span_on, subtract
from app.worktime.models.absence import AbsenceState, WorktimeAbsence
from app.worktime.models.category import WorktimeAbsenceCategory
from app.worktime.services.absence_facts import LIVE_STATES, category_label, everyone_label
from app.worktime.services.absence_periods import period_of
from app.worktime.services.breaks import list_breaks
from app.worktime.services.person_hours import people_hours


@dataclass(frozen=True)
class AvailabilityBreak:
    name: str
    starts_at: dt.time
    ends_at: dt.time
    counts_as_working_time: bool


@dataclass(frozen=True)
class AvailabilityAbsence:
    """What one absence takes of the day, with both labels as its fact states them."""

    absence_id: uuid.UUID
    # `requested` or `approved`; only an approved one takes the time.
    state: str
    intervals: tuple[Interval, ...]
    category_label: dict[str, Any]
    everyone_label: dict[str, Any] | None


@dataclass(frozen=True)
class PersonAvailability:
    """One day by the wall clock (Europe/Zurich)."""

    day: dt.date
    # False: no working pattern is in force that day. True without an interval: the person is off.
    hours_known: bool
    intervals: tuple[Interval, ...]
    # All that hold at the location that weekday, also beside the person's own hours.
    breaks: tuple[AvailabilityBreak, ...]
    absences: tuple[AvailabilityAbsence, ...]
    # None: the hours are unknown.
    plannable_minutes: int | None


@dataclass(frozen=True)
class _Stated:
    absence_id: uuid.UUID
    state: AbsenceState
    period: Period
    category_label: dict[str, Any]
    everyone_label: dict[str, Any] | None


def _absences(
    db: Session, *, dealership_id: uuid.UUID, user_ids: Collection[uuid.UUID], first_day: dt.date, last_day: dt.date
) -> dict[uuid.UUID, list[_Stated]]:
    found: dict[uuid.UUID, list[_Stated]] = {user_id: [] for user_id in user_ids}
    rows = db.execute(
        select(WorktimeAbsence, WorktimeAbsenceCategory)
        .join(WorktimeAbsenceCategory, WorktimeAbsenceCategory.id == WorktimeAbsence.category_id)
        .where(
            WorktimeAbsence.tenant_id == dealership_id,
            WorktimeAbsence.user_id.in_(found),
            WorktimeAbsence.state.in_(LIVE_STATES),
            WorktimeAbsence.first_day <= last_day,
            WorktimeAbsence.last_day >= first_day,
        )
        .order_by(WorktimeAbsence.first_day, WorktimeAbsence.id)
        .execution_options(populate_existing=True)
    )
    for absence, category in rows:
        found[absence.user_id].append(
            _Stated(absence.id, absence.state, period_of(absence), category_label(category), everyone_label(category))
        )
    return found


def availability_of(
    db: Session,
    *,
    dealership_id: uuid.UUID,
    people: Mapping[uuid.UUID, uuid.UUID | None],
    first_day: dt.date,
    last_day: dt.date,
) -> dict[uuid.UUID, list[PersonAvailability]]:
    """Per user of `people`, every day from `first_day` to `last_day`, both included. `people` names each user's
    location, whose breaks they take: the caller's own answer, since a planner may plan somebody elsewhere than at
    their primary location. None: only the breaks that hold everywhere."""

    if not people:
        return {}
    hours = people_hours(db, dealership_id=dealership_id, user_ids=list(people))
    breaks = list_breaks(db, dealership_id=dealership_id)
    absences = _absences(db, dealership_id=dealership_id, user_ids=people, first_day=first_day, last_day=last_day)

    def on(user_id: uuid.UUID, location_id: uuid.UUID | None, day: dt.date) -> PersonAvailability:
        intervals = hours[user_id].intervals_on(day)
        known = hours[user_id].known(day)
        rests = [
            row for row in breaks if row.location_id in (None, location_id) and row.weekdays & 1 << day.weekday()
        ]
        spans = [(absence, span_on(absence.period, day, intervals)) for absence in absences[user_id]]
        taken = [(row.starts_at, row.ends_at) for row in rests if not row.counts_as_working_time]
        taken += [part for absence, span in spans if absence.state is AbsenceState.APPROVED for part in span]
        return PersonAvailability(
            day=day,
            hours_known=known,
            intervals=tuple(intervals),
            breaks=tuple(
                AvailabilityBreak(row.name, row.starts_at, row.ends_at, row.counts_as_working_time) for row in rests
            ),
            absences=tuple(
                AvailabilityAbsence(
                    absence.absence_id, absence.state.value, tuple(span), absence.category_label, absence.everyone_label
                )
                for absence, span in spans
                if span
            ),
            plannable_minutes=minutes(subtract(intervals, taken)) if known else None,
        )

    days = [first_day + dt.timedelta(days=n) for n in range((last_day - first_day).days + 1)]
    return {user_id: [on(user_id, location_id, day) for day in days] for user_id, location_id in people.items()}
