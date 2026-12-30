"""Planning's outbound references (KAN-808; rule 10, ADR-107): the platform
ids its rows hold. Read-only — see app.core.reconciliation for the
mechanism; a finding is reported, never repaired.

- every row names a Betrieb that exists (`tenant_id`, ADR-221 T7);
- a resource names a location and, for a person, a user that exist;
- an active person resource whose user is deactivated: the planner still
  offers someone who has left (the manager deactivates the resource);
- a booking's release and an overruled warning name a user that exists;
- a copied break names a location, and a copied absence a user, that exist (KAN-1874);
- the copy of a person's working hours says what worktime, their owner, says (KAN-1872), and every
  planner person whose hours worktime knows has a copy. Both wait until worktime's last write of the
  person is an hour old, because its fact may still be on its way; a copy whose person worktime does
  not know at all is reported at once. Hours missing for somebody who is no planner person are not
  reported: nothing reads them until the person joins the planner, and then they are;
- what planning works out of a planner person's days from its three copies is what worktime works out
  itself (KAN-1874; `worktime.public.availability_of`), from 31 days back to 366 ahead: hours, breaks,
  absences with their labels, plannable minutes. It finds a copied break or absence changed by hand or
  never arrived, which no row of the copy could tell; the finding is the person's resource. A Betrieb
  with a fact of worktime still on its way is left for the next night; a dead one is not waited for;
- the actor columns of every table that has them (KAN-243).

A booking's caller references (an order, a job, a car) belong to contexts
above planning, which planning cannot read: the caller's own reconciliation
checks them through a planning.public builder (ADR-221 T6).
"""

import datetime as dt
import uuid
from collections.abc import Sequence

from sqlalchemy import exists, select
from sqlalchemy.orm import Session

from app.core.base import utcnow
from app.core.outbox_model import OutboxMessage
from app.core.reconciliation import ReconciliationRun, ReferenceCheck, RowsCheck, StateCheck, run_reconciliation
from app.core.relative_dates import today_in_session_zone
from app.core.unpublished_facts import pending
from app.planning.models.booking import Booking, BookingResource, OverruledWarning
from app.planning.models.fixed_break import FixedBreak
from app.planning.models.lists import Qualification, TechnicianType, WorkplaceType
from app.planning.models.person_absence import PersonAbsence
from app.planning.models.person_hours import PersonHours
from app.planning.models.resource import Resource, ResourceDepartment, ResourceKind, ResourceQualification
from app.planning.models.starting_set import StartingSet
from app.planning.services.person_days import PersonDay, person_days
from app.platform.public import (
    actor_reference_checks,
    dealership_reference_check,
    location_reference_check,
    user_is_deactivated,
    user_reference_check,
)
from app.worktime.public import PatternState, PersonAvailability, availability_of, pattern_states

CONTEXT = "planning"
WORKTIME = "worktime"

# Every planning table with created_by / updated_by (KAN-243).
ACTOR_TABLES = (WorkplaceType, TechnicianType, Qualification, Resource, Booking)


def _tenant_checks() -> list[ReferenceCheck | StateCheck]:
    return [
        dealership_reference_check(
            label=f"{model.__tablename__}.tenant_id -> dealership.id",
            source_model=model,
            source_row_id_column=model.id,
            source_fk_column=model.tenant_id,
        )
        for model in (
            WorkplaceType,
            TechnicianType,
            Qualification,
            Resource,
            ResourceQualification,
            ResourceDepartment,
            PersonHours,
            FixedBreak,
            PersonAbsence,
            Booking,
            BookingResource,
            OverruledWarning,
            StartingSet,
        )
    ]


# How long `worktime.pattern.changed` may be on its way, counted from the owner's last write.
_OUTBOX_LAG_GRACE = dt.timedelta(hours=1)


def _owned_hours(db: Session) -> dict[tuple[uuid.UUID, uuid.UUID], PatternState]:
    """Worktime's state per Betrieb and user. Read after planning's rows, so a change in between is
    a fresh one and left out."""

    return {(state.tenant_id, state.user_id): state for state in pattern_states(db)}


def _settled(state: PatternState) -> bool:
    return state.changed_at < utcnow() - _OUTBOX_LAG_GRACE


def _hours_unlike_the_owners(db: Session) -> Sequence[uuid.UUID]:
    copies = db.execute(
        select(
            PersonHours.id,
            PersonHours.tenant_id,
            PersonHours.user_id,
            PersonHours.source_version,
            PersonHours.patterns,
        )
    ).all()
    owned = _owned_hours(db)
    found: list[uuid.UUID] = []
    for row_id, tenant_id, user_id, version, patterns in copies:
        state = owned.get((tenant_id, user_id))
        if state is None or (_settled(state) and (state.version, state.patterns) != (version, patterns)):
            found.append(row_id)
    return found


def _people_without_their_hours(db: Session) -> Sequence[uuid.UUID]:
    """The planner persons with no copy at all: there is no copy's row to report, so the finding is
    the person's resource."""

    people = db.execute(
        select(Resource.id, Resource.tenant_id, Resource.user_id)
        .outerjoin(
            PersonHours, (PersonHours.tenant_id == Resource.tenant_id) & (PersonHours.user_id == Resource.user_id)
        )
        .where(Resource.kind == ResourceKind.PERSON, PersonHours.id.is_(None))
    ).all()
    owned = _owned_hours(db)
    return [
        resource_id
        for resource_id, tenant_id, user_id in people
        if (state := owned.get((tenant_id, user_id))) is not None and _settled(state)
    ]


# As far back as worktime states an absence again (`scripts/restate_worktime_facts.py`), and a year ahead.
_DAYS_BACK, _DAYS_AHEAD = dt.timedelta(days=31), dt.timedelta(days=366)


def _facts_on_their_way(db: Session, dealership_id: uuid.UUID) -> bool:
    return bool(
        db.scalar(
            select(
                exists().where(
                    pending(),
                    OutboxMessage.tenant_id == dealership_id,
                    OutboxMessage.producer == WORKTIME,
                )
            )
        )
    )


def _as_planned(day: PersonDay) -> tuple[object, ...]:
    return (
        day.day,
        day.hours_known,
        day.intervals,
        sorted((rest.name, rest.starts_at, rest.ends_at, rest.counts_as_working_time) for rest in day.breaks),
        [
            (
                absent.absence.absence_id,
                absent.absence.state.value,
                absent.intervals,
                absent.absence.category_label,
                absent.absence.everyone_label,
            )
            for absent in day.absences
        ],
        day.plannable_minutes,
    )


def _as_owned(day: PersonAvailability) -> tuple[object, ...]:
    return (
        day.day,
        day.hours_known,
        day.intervals,
        sorted((rest.name, rest.starts_at, rest.ends_at, rest.counts_as_working_time) for rest in day.breaks),
        [
            (absent.absence_id, absent.state, absent.intervals, absent.category_label, absent.everyone_label)
            for absent in day.absences
        ],
        day.plannable_minutes,
    )


def _with_other_days(db: Session, dealership_id: uuid.UUID, people: Sequence[Resource]) -> list[Resource]:
    """Those of the Betrieb's `people` whose days planning and worktime do not work out alike."""

    today = today_in_session_zone()[0]
    window = {"first_day": today - _DAYS_BACK, "last_day": today + _DAYS_AHEAD}
    planned = person_days(db, dealership_id=dealership_id, resources=people, **window)
    owned = availability_of(
        db,
        dealership_id=dealership_id,
        people={person.user_id: person.location_id for person in people if person.user_id is not None},
        **window,
    )
    return [
        person
        for person in people
        if person.user_id is not None
        and [_as_planned(day) for day in planned[person.id]] != [_as_owned(day) for day in owned[person.user_id]]
    ]


def _days_unlike_the_owners(db: Session) -> Sequence[uuid.UUID]:
    people: dict[uuid.UUID, list[Resource]] = {}
    for person in db.scalars(
        select(Resource).where(Resource.kind == ResourceKind.PERSON).order_by(Resource.tenant_id, Resource.id)
    ):
        people.setdefault(person.tenant_id, []).append(person)
    found: list[uuid.UUID] = []
    for dealership_id, planned in people.items():
        others = _with_other_days(db, dealership_id, planned)
        if others and not _facts_on_their_way(db, dealership_id):
            # A second look: a fact stated and delivered between the two reads is no finding.
            found += [person.id for person in _with_other_days(db, dealership_id, others)]
    return found


CHECKS: list[ReferenceCheck | StateCheck | RowsCheck] = [
    *_tenant_checks(),
    location_reference_check(
        label="planning_resource.location_id -> location.id",
        source_model=Resource,
        source_row_id_column=Resource.id,
        source_fk_column=Resource.location_id,
    ),
    user_reference_check(
        label="planning_resource.user_id -> user.id",
        source_model=Resource,
        source_row_id_column=Resource.id,
        source_fk_column=Resource.user_id,
        nullable=True,  # a workplace names no user
    ),
    user_reference_check(
        label="planning_booking.released_by -> user.id",
        source_model=Booking,
        source_row_id_column=Booking.id,
        source_fk_column=Booking.released_by,
        nullable=True,  # a booked booking, or one released by the system
    ),
    user_reference_check(
        label="planning_overruled_warning.overruled_by -> user.id",
        source_model=OverruledWarning,
        source_row_id_column=OverruledWarning.id,
        source_fk_column=OverruledWarning.overruled_by,
    ),
    user_reference_check(
        label="planning_person_hours.user_id -> user.id",
        source_model=PersonHours,
        source_row_id_column=PersonHours.id,
        source_fk_column=PersonHours.user_id,
    ),
    location_reference_check(
        label="planning_break.location_id -> location.id",
        source_model=FixedBreak,
        source_row_id_column=FixedBreak.id,
        source_fk_column=FixedBreak.location_id,
        nullable=True,  # a break at every location
    ),
    user_reference_check(
        label="planning_absence.user_id -> user.id",
        source_model=PersonAbsence,
        source_row_id_column=PersonAbsence.id,
        source_fk_column=PersonAbsence.user_id,
    ),
    RowsCheck(
        label="planning_person_hours differs from worktime's patterns",
        source_model=PersonHours,
        find=_hours_unlike_the_owners,
    ),
    RowsCheck(
        label="person resource without the working hours worktime knows",
        source_model=Resource,
        find=_people_without_their_hours,
    ),
    RowsCheck(
        label="planner person whose days differ from worktime's",
        source_model=Resource,
        find=_days_unlike_the_owners,
    ),
    StateCheck(
        label="active person resource whose user is deactivated",
        source_model=Resource,
        source_row_id_column=Resource.id,
        where=lambda: (Resource.kind == ResourceKind.PERSON)
        & Resource.is_active.is_(True)
        & user_is_deactivated(Resource.user_id, correlate=Resource),
    ),
    *actor_reference_checks(*ACTOR_TABLES),
]


def run(db: Session) -> ReconciliationRun:
    return run_reconciliation(db, context=CONTEXT, checks=CHECKS)
