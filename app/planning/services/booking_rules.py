"""The planner's rules (KAN-808; ADR-221 (2); slice 1, section 3.8): one pure
read that every booking entry point calls, under the Betrieb's booking lock
(`locks.lock_bookings`), before it writes.

`judge` answers a `Verdict`: what refuses the write and what warns.

Refused (409, with the bookings in the way):

- `planning_car_at_another_workplace` (check 16): the same car on work at
  another workplace at an overlapping time.
- `planning_workplace_taken` (check 16): another car on work at the same
  workplace at an overlapping time. The same car twice at one workplace —
  two jobs on one car — is allowed.
- `planning_person_twice_on_job` (check 17): the same person on the same job
  twice at an overlapping time. Two people on one job, and one person on two
  different jobs at one time, are allowed (Anto, 2026-11-25).

Warned and bookable (Anto, 2026-11-25):

- `outside_working_hours` (check 18), per person: a piece of the booking,
  split per local day (Europe/Zurich), that lies outside that day's working
  hours (both intervals, a lunch break between them), by the working pattern
  in force on that day. A day with no pattern in force gives no warning; a day
  the pattern in force does not work is outside.
- `person_absent`, per person: an approved absence takes part of the time
  (ADR-522 (5)), beside `outside_working_hours` where that holds too. A
  requested one warns of nothing.
- `before_drop_off`: work of reference R starting before R's drop-off slot
  ends; `after_pick_up`: work of R ending after R's pick-up slot starts.
- `resource_blocked`: a resource held by an active block at an overlapping
  time.

Checks 16 and 17 are between work bookings; the car is checked within the
Betrieb only (Anto, 2026-11-25). Two intervals overlap when one starts
before the other ends and ends after it starts, so bookings that only touch
do not. Released bookings hold nothing; the booking being moved is not
judged against itself. A block is judged by nothing: a block is always
possible, and the bookings it hits are marked «neu einplanen»
(`bookings_hit_by_block`). Working hours are local wall-clock times; the
instants are UTC (`app.core.relative_dates.session_zone`).
"""

from __future__ import annotations

import datetime as dt
import uuid
from collections import defaultdict
from collections.abc import Collection, Iterable, Sequence
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.relative_dates import session_zone
from app.planning.models.booking import Booking, BookingKind, BookingResource, BookingStatus, WarningCode
from app.planning.models.resource import Resource, ResourceKind
from app.planning.services.person_absences import AbsenceCopy, absences_of, absent_during
from app.planning.services.person_hours import HoursPattern, intervals_on, patterns_of

CAR_AT_ANOTHER_WORKPLACE = "planning_car_at_another_workplace"
WORKPLACE_TAKEN = "planning_workplace_taken"
PERSON_TWICE_ON_JOB = "planning_person_twice_on_job"


@dataclass(frozen=True)
class ResourceFacts:
    id: uuid.UUID
    kind: ResourceKind


@dataclass(frozen=True)
class Candidate:
    """The booking as it would stand after the write."""

    dealership_id: uuid.UUID
    kind: BookingKind
    starts_at: dt.datetime
    ends_at: dt.datetime
    resources: tuple[ResourceFacts, ...]
    vehicle_id: uuid.UUID | None = None
    reference_id: uuid.UUID | None = None
    job_id: uuid.UUID | None = None
    # The booking being moved: never judged against itself.
    replaces_booking_id: uuid.UUID | None = None


@dataclass(frozen=True)
class Refusal:
    reason: str
    booking_ids: tuple[uuid.UUID, ...]
    resource_id: uuid.UUID | None = None


@dataclass(frozen=True)
class BookingWarning:
    code: WarningCode
    resource_id: uuid.UUID | None = None
    against_booking_id: uuid.UUID | None = None
    # `person_absent`: the approved absences it is about.
    absence_ids: tuple[uuid.UUID, ...] = ()


@dataclass(frozen=True)
class Verdict:
    refusals: tuple[Refusal, ...]
    warnings: tuple[BookingWarning, ...]

    @property
    def warning_codes(self) -> frozenset[WarningCode]:
        return frozenset(warning.code for warning in self.warnings)


# --- reads ----------------------------------------------------------------------------------


def _overlapping(
    db: Session,
    *,
    dealership_id: uuid.UUID,
    starts_at: dt.datetime,
    ends_at: dt.datetime,
    kinds: Collection[BookingKind],
    exclude: uuid.UUID | None,
) -> list[Booking]:
    stmt = select(Booking).where(
        Booking.tenant_id == dealership_id,
        Booking.status == BookingStatus.BOOKED,
        Booking.kind.in_(list(kinds)),
        Booking.starts_at < ends_at,
        Booking.ends_at > starts_at,
    )
    if exclude is not None:
        stmt = stmt.where(Booking.id != exclude)
    return list(db.scalars(stmt.order_by(Booking.starts_at, Booking.id).execution_options(populate_existing=True)))


def resources_of(db: Session, booking_ids: Iterable[uuid.UUID]) -> dict[uuid.UUID, list[ResourceFacts]]:
    """Each booking's resources, with their kind, in the order they were written."""

    ids = set(booking_ids)
    found: dict[uuid.UUID, list[ResourceFacts]] = {booking_id: [] for booking_id in ids}
    if not ids:
        return found
    rows = db.execute(
        select(BookingResource.booking_id, Resource.id, Resource.kind)
        .join(Resource, Resource.id == BookingResource.resource_id)
        .where(BookingResource.booking_id.in_(ids))
        .order_by(BookingResource.id)
    )
    for booking_id, resource_id, kind in rows:
        found[booking_id].append(ResourceFacts(id=resource_id, kind=kind))
    return found


def workplace_of(resources: Sequence[ResourceFacts]) -> uuid.UUID | None:
    """The workplace a work booking holds (KAN-814 part 2b reads it too)."""

    return _workplace(resources)


def _workplace(resources: Sequence[ResourceFacts]) -> uuid.UUID | None:
    return next((resource.id for resource in resources if resource.kind is ResourceKind.WORKPLACE), None)


# --- the refusals ---------------------------------------------------------------------------


def _refusals(db: Session, candidate: Candidate) -> list[Refusal]:
    if candidate.kind is not BookingKind.WORK:
        return []
    others = _overlapping(
        db,
        dealership_id=candidate.dealership_id,
        starts_at=candidate.starts_at,
        ends_at=candidate.ends_at,
        kinds=(BookingKind.WORK,),
        exclude=candidate.replaces_booking_id,
    )
    held = resources_of(db, (other.id for other in others))
    workplace = _workplace(candidate.resources)
    people = {resource.id for resource in candidate.resources if resource.kind is ResourceKind.PERSON}

    car_elsewhere: list[uuid.UUID] = []
    workplace_taken: list[uuid.UUID] = []
    twice: dict[uuid.UUID, list[uuid.UUID]] = defaultdict(list)
    for other in others:
        other_workplace = _workplace(held[other.id])
        if other.vehicle_id == candidate.vehicle_id and other_workplace != workplace:
            car_elsewhere.append(other.id)
        if other_workplace == workplace and other.vehicle_id != candidate.vehicle_id:
            workplace_taken.append(other.id)
        if other.job_id == candidate.job_id:
            for resource in held[other.id]:
                if resource.id in people:
                    twice[resource.id].append(other.id)

    refusals: list[Refusal] = []
    if car_elsewhere:
        refusals.append(Refusal(reason=CAR_AT_ANOTHER_WORKPLACE, booking_ids=tuple(car_elsewhere)))
    if workplace_taken:
        refusals.append(Refusal(reason=WORKPLACE_TAKEN, booking_ids=tuple(workplace_taken), resource_id=workplace))
    for person in sorted(twice):
        refusals.append(Refusal(reason=PERSON_TWICE_ON_JOB, booking_ids=tuple(twice[person]), resource_id=person))
    return refusals


# --- the warnings ---------------------------------------------------------------------------


def _local_day_pieces(starts_at: dt.datetime, ends_at: dt.datetime) -> list[tuple[dt.date, dt.datetime, dt.datetime]]:
    """`[starts_at, ends_at)` cut at each local midnight: (local date, start, end)
    per day it touches, the instants in UTC. A day of 23 or 25 hours (a
    daylight-saving change) is cut at its real midnights."""

    zone = session_zone()
    pieces: list[tuple[dt.date, dt.datetime, dt.datetime]] = []
    day = starts_at.astimezone(zone).date()
    while True:
        day_start = dt.datetime.combine(day, dt.time(0), tzinfo=zone).astimezone(dt.UTC)
        next_start = dt.datetime.combine(day + dt.timedelta(days=1), dt.time(0), tzinfo=zone).astimezone(dt.UTC)
        piece_start, piece_end = max(starts_at, day_start), min(ends_at, next_start)
        if piece_start < piece_end:
            pieces.append((day, piece_start, piece_end))
        if next_start >= ends_at:
            return pieces
        day += dt.timedelta(days=1)


def outside_working_hours(
    patterns: Sequence[HoursPattern], starts_at: dt.datetime, ends_at: dt.datetime
) -> bool:
    """Whether any piece of the interval lies outside the person's working
    hours that day. A day with no pattern in force — the hours are unknown —
    is never outside (rule 7: «not set» is quiet)."""

    for day, piece_start, piece_end in _local_day_pieces(starts_at, ends_at):
        intervals = intervals_on(patterns, day)
        if intervals is None:
            continue
        if not any(start <= piece_start and piece_end <= end for start, end in intervals):
            return True
    return False


def _users_of(db: Session, dealership_id: uuid.UUID, person_ids: Collection[uuid.UUID]) -> dict[uuid.UUID, uuid.UUID]:
    if not person_ids:
        return {}
    rows = db.execute(
        select(Resource.id, Resource.user_id).where(
            Resource.tenant_id == dealership_id, Resource.id.in_(set(person_ids)), Resource.user_id.is_not(None)
        )
    )
    return {resource_id: user_id for resource_id, user_id in rows if user_id is not None}


def _working_hours_of(
    db: Session, dealership_id: uuid.UUID, person_ids: Collection[uuid.UUID]
) -> dict[uuid.UUID, list[HoursPattern]]:
    """Each person resource's working patterns, held by the user it is."""

    users = _users_of(db, dealership_id, person_ids)
    patterns = patterns_of(db, dealership_id=dealership_id, user_ids=set(users.values()))
    return {resource_id: patterns[user_id] for resource_id, user_id in users.items()}


def absences_during(
    db: Session,
    *,
    dealership_id: uuid.UUID,
    person_ids: Collection[uuid.UUID],
    starts_at: dt.datetime,
    ends_at: dt.datetime,
) -> dict[uuid.UUID, list[AbsenceCopy]]:
    """The approved absences that take part of `[starts_at, ends_at)`, per person resource; only who is absent then
    has an entry."""

    users = _users_of(db, dealership_id, person_ids)
    zone = session_zone()
    absences = absences_of(
        db,
        dealership_id=dealership_id,
        user_ids=set(users.values()),
        first_day=starts_at.astimezone(zone).date(),
        last_day=ends_at.astimezone(zone).date(),
    )
    patterns = patterns_of(db, dealership_id=dealership_id, user_ids=[user for user in absences if absences[user]])
    found = {
        resource_id: [
            absence
            for absence in absences[user_id]
            if absent_during(absence, patterns[user_id], starts_at, ends_at)
        ]
        for resource_id, user_id in users.items()
    }
    return {resource_id: taking for resource_id, taking in found.items() if taking}


def slots_of(
    db: Session, *, dealership_id: uuid.UUID, reference_id: uuid.UUID, exclude: uuid.UUID | None = None
) -> list[Booking]:
    """Reference R's booked drop-off and pick-up slots."""

    stmt = select(Booking).where(
        Booking.tenant_id == dealership_id,
        Booking.reference_id == reference_id,
        Booking.status == BookingStatus.BOOKED,
        Booking.kind.in_([BookingKind.DROP_OFF, BookingKind.PICK_UP]),
    )
    if exclude is not None:
        stmt = stmt.where(Booking.id != exclude)
    return list(db.scalars(stmt.order_by(Booking.starts_at, Booking.id).execution_options(populate_existing=True)))


def slot_warnings(starts_at: dt.datetime, ends_at: dt.datetime, slots: Iterable[Booking]) -> list[BookingWarning]:
    """Work at `[starts_at, ends_at)` against R's slots: before the drop-off
    (it starts before a drop-off slot ends), after the pick-up (it ends after
    a pick-up slot starts)."""

    found: list[BookingWarning] = []
    for slot in slots:
        if slot.kind is BookingKind.DROP_OFF and starts_at < slot.ends_at:
            found.append(BookingWarning(code=WarningCode.BEFORE_DROP_OFF, against_booking_id=slot.id))
        if slot.kind is BookingKind.PICK_UP and ends_at > slot.starts_at:
            found.append(BookingWarning(code=WarningCode.AFTER_PICK_UP, against_booking_id=slot.id))
    return found


def blocked_during(
    db: Session,
    *,
    dealership_id: uuid.UUID,
    resource_ids: Collection[uuid.UUID],
    starts_at: dt.datetime,
    ends_at: dt.datetime,
) -> set[uuid.UUID]:
    """Those of `resource_ids` that a block holds for any part of `[starts_at, ends_at)`."""

    blocks = _overlapping(
        db, dealership_id=dealership_id, starts_at=starts_at, ends_at=ends_at, kinds=(BookingKind.BLOCK,), exclude=None
    )
    held = resources_of(db, (block.id for block in blocks))
    return {resource.id for resources in held.values() for resource in resources} & set(resource_ids)


def _warnings(db: Session, candidate: Candidate) -> list[BookingWarning]:
    if candidate.kind is BookingKind.BLOCK:
        return []
    warnings: list[BookingWarning] = []
    people = [resource.id for resource in candidate.resources if resource.kind is ResourceKind.PERSON]
    patterns = _working_hours_of(db, candidate.dealership_id, people)
    absent = absences_during(
        db,
        dealership_id=candidate.dealership_id,
        person_ids=people,
        starts_at=candidate.starts_at,
        ends_at=candidate.ends_at,
    )
    for person in people:
        if outside_working_hours(patterns[person], candidate.starts_at, candidate.ends_at):
            warnings.append(BookingWarning(code=WarningCode.OUTSIDE_WORKING_HOURS, resource_id=person))
        if person in absent:
            absence_ids = tuple(absence.absence_id for absence in absent[person])
            warnings.append(
                BookingWarning(code=WarningCode.PERSON_ABSENT, resource_id=person, absence_ids=absence_ids)
            )

    if candidate.kind is BookingKind.WORK and candidate.reference_id is not None:
        slots = slots_of(db, dealership_id=candidate.dealership_id, reference_id=candidate.reference_id)
        warnings += slot_warnings(candidate.starts_at, candidate.ends_at, slots)

    blocks = _overlapping(
        db,
        dealership_id=candidate.dealership_id,
        starts_at=candidate.starts_at,
        ends_at=candidate.ends_at,
        kinds=(BookingKind.BLOCK,),
        exclude=candidate.replaces_booking_id,
    )
    held = resources_of(db, (block.id for block in blocks))
    mine = [resource.id for resource in candidate.resources]
    for block in blocks:
        blocked = {resource.id for resource in held[block.id]}
        for resource_id in mine:
            if resource_id in blocked:
                warnings.append(
                    BookingWarning(code=WarningCode.RESOURCE_BLOCKED, resource_id=resource_id, against_booking_id=block.id)
                )
    return warnings


def judge(db: Session, candidate: Candidate) -> Verdict:
    """What refuses the candidate and what warns. Reads only."""

    return Verdict(refusals=tuple(_refusals(db, candidate)), warnings=tuple(_warnings(db, candidate)))


# --- what a write leaves in the wrong place -------------------------------------------------


def bookings_hit_by_block(
    db: Session,
    *,
    dealership_id: uuid.UUID,
    resource_ids: Collection[uuid.UUID],
    starts_at: dt.datetime,
    ends_at: dt.datetime,
    block_id: uuid.UUID | None,
) -> list[Booking]:
    """The booked non-block bookings holding one of the block's resources at
    an overlapping time."""

    others = _overlapping(
        db,
        dealership_id=dealership_id,
        starts_at=starts_at,
        ends_at=ends_at,
        kinds=(BookingKind.WORK, BookingKind.DROP_OFF, BookingKind.PICK_UP),
        exclude=block_id,
    )
    held = resources_of(db, (other.id for other in others))
    wanted = set(resource_ids)
    return [other for other in others if any(resource.id in wanted for resource in held[other.id])]


def work_outside_slots(db: Session, *, dealership_id: uuid.UUID, reference_id: uuid.UUID) -> dict[uuid.UUID, uuid.UUID]:
    """Reference R's booked work that starts before a drop-off slot ends or
    ends after a pick-up slot starts: work id -> the first slot it is outside."""

    slots = slots_of(db, dealership_id=dealership_id, reference_id=reference_id)
    if not slots:
        return {}
    work = db.scalars(
        select(Booking)
        .where(
            Booking.tenant_id == dealership_id,
            Booking.reference_id == reference_id,
            Booking.status == BookingStatus.BOOKED,
            Booking.kind == BookingKind.WORK,
        )
        .order_by(Booking.starts_at, Booking.id)
        .execution_options(populate_existing=True)
    )
    outside: dict[uuid.UUID, uuid.UUID] = {}
    for booking in work:
        found = slot_warnings(booking.starts_at, booking.ends_at, slots)
        if found and found[0].against_booking_id is not None:
            outside[booking.id] = found[0].against_booking_id
    return outside
