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
- the actor columns of every table that has them (KAN-243).

A booking's caller references (an order, a job, a car) belong to contexts
above planning, which planning cannot read: the caller's own reconciliation
checks them through a planning.public builder (ADR-221 T6).
"""

import datetime as dt
import uuid
from collections.abc import Sequence

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.base import utcnow
from app.core.reconciliation import ReconciliationRun, ReferenceCheck, RowsCheck, StateCheck, run_reconciliation
from app.planning.models.booking import Booking, BookingResource, OverruledWarning
from app.planning.models.fixed_break import FixedBreak
from app.planning.models.lists import Qualification, TechnicianType, WorkplaceType
from app.planning.models.person_absence import PersonAbsence
from app.planning.models.person_hours import PersonHours
from app.planning.models.resource import Resource, ResourceDepartment, ResourceKind, ResourceQualification
from app.planning.models.starting_set import StartingSet
from app.platform.public import (
    actor_reference_checks,
    dealership_reference_check,
    location_reference_check,
    user_is_deactivated,
    user_reference_check,
)
from app.worktime.public import PatternState, pattern_states

CONTEXT = "planning"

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
