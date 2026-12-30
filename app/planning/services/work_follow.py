"""The planner follows the workshop (KAN-814 part 2b; decisions 43 and 85;
Anto's answers of 2026-11-28 and 2026-11-29).

Two writes another context calls when work really happens, each owning its
transaction (ADR-047 pattern B), under the Betrieb's booking lock, idempotent
by key. Unlike `book` and `move` they **never refuse**: a technician's start
is never refused for planning reasons (decision 43), and ending work only frees
time.

- `follow_work_start` — a technician started work on a job at an instant:
  1. **his booking of today** — a work booking of this job, holding his planner
     person, not released, overlapping the start's Europe/Zurich day and not
     ended at the start; the earliest — **moves to the real start**, rounded
     down to the planner's grid (O6), keeping its length (`moved`). Shared with
     colleagues, only his part moves: he leaves it and gets his own booking at
     the same workplace from the real start, as long as the shared one
     (`split_out`); a colleague's booking never moves because he started.
  2. Without such a booking, **he is put into the plan** at the workplace of
     the car that day — the car's work booking holding the start, else the one
     nearest it — for the offered time left, rounded up to the grid, at least
     one step (`entered`).
  3. The car has no workplace that day: **nothing is written** (`not_planned`;
     Anto, 2026-11-28, answer A: the running clock shows he is busy).
  A booking that would have been refused is written and **marked «neu
  einplanen»** with a cause naming the booking in the way
  (`workplace_taken`, `car_at_another_workplace`, `person_twice_on_job`);
  a warning (outside his working hours — Anto, 2026-11-29: one entry, warned —,
  before the drop-off, after the pick-up, a blocked resource) is recorded as
  **overruled by the clock start** (`OverruleBasis.CLOCK_START`), with his
  name and the time, and an audit row.
- `end_work_of_job` — the job's last labour position was done at an instant
  (decision 85; Anto, 2026-11-29): each of the job's work bookings running at
  that instant **ends then**, rounded up to the grid; one that has not started
  is **released**; one already over is left. Not judged: shortening only frees
  time. A move clears «neu einplanen».

Each publishes planning's usual facts (`booked`, `moved`, `released`,
`marked_for_replanning`). A key seen before returns what that call wrote and
writes nothing again.
"""

from __future__ import annotations

import datetime as dt
import enum
import math
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.audit import record_audit_event
from app.core.base import utcnow
from app.core.errors import ConflictError, UnprocessableEntityError
from app.core.idempotency import find_cached_response, store_response
from app.core.relative_dates import session_zone
from app.planning.models.booking import (
    Booking,
    BookingChange,
    BookingKind,
    BookingResource,
    BookingStatus,
    OverruleBasis,
    ReplanCause,
)
from app.planning.models.resource import Resource, ResourceKind
from app.planning.services import booking_marks as marks
from app.planning.services import booking_rules as rules
from app.planning.services import bookings as _b
from app.planning.services.booking_facts import (
    BOOKING_BOOKED_EVENT,
    BOOKING_MOVED_EVENT,
    BOOKING_RELEASED_EVENT,
    publish_booking_fact,
)
from app.planning.services.booking_marks import ENTITY_TYPE
from app.planning.services.booking_records import (
    BookingRecord,
    LabelledId,
    LabelledJob,
    Reference,
    addition_number_of,
    bookings_by_id,
    record_of,
    records_of,
    resource_ids_of,
)
from app.planning.services.locks import lock_bookings
from app.planning.services.planner_settings import grid_minutes
from app.planning.services.platform_refs import require_active_location

_REFUSAL_CAUSE = {
    rules.WORKPLACE_TAKEN: ReplanCause.WORKPLACE_TAKEN,
    rules.CAR_AT_ANOTHER_WORKPLACE: ReplanCause.CAR_AT_ANOTHER_WORKPLACE,
    rules.PERSON_TWICE_ON_JOB: ReplanCause.PERSON_TWICE_ON_JOB,
}


class WorkStartResult(enum.StrEnum):
    MOVED = "moved"
    SPLIT_OUT = "split_out"
    ENTERED = "entered"
    NOT_PLANNED = "not_planned"


class NotPlannedBecause(enum.StrEnum):
    # The user is no active planner person of the Betrieb.
    NO_PLANNER_PERSON = "no_planner_person"
    # The car has no workplace booked that day (Anto, 2026-11-28, answer A).
    NO_WORKPLACE_TODAY = "no_workplace_today"
    # The grid (O6) is not set at his location.
    GRID_NOT_SET = "grid_not_set"
    # His planner location differs from the workplace's (a booking holds one location).
    OTHER_LOCATION = "other_location"
    # The car's workplace that day was deactivated: no entry is made on it.
    WORKPLACE_INACTIVE = "workplace_inactive"
    # The workplace's location was deactivated: the planner there is left as it is.
    LOCATION_INACTIVE = "location_inactive"


@dataclass(frozen=True)
class WorkStartOutcome:
    result: WorkStartResult
    # His booking as it now stands (moved, split out or entered), else None.
    booking: BookingRecord | None
    # The shared booking he left (split_out), else None.
    left: BookingRecord | None
    marked_for_replanning: tuple[BookingRecord, ...]
    not_planned_because: NotPlannedBecause | None = None


@dataclass(frozen=True)
class WorkEndOutcome:
    ended: tuple[BookingRecord, ...]
    released: tuple[BookingRecord, ...]


# --- time ------------------------------------------------------------------------------------


def _floor(instant: dt.datetime, grid: int) -> dt.datetime:
    local = instant.astimezone(session_zone()).replace(second=0, microsecond=0)
    minutes = local.hour * 60 + local.minute
    return (local - dt.timedelta(minutes=minutes % grid)).astimezone(dt.UTC)


def _ceil(instant: dt.datetime, grid: int) -> dt.datetime:
    floored = _floor(instant, grid)
    return floored if floored == instant.astimezone(dt.UTC) else floored + dt.timedelta(minutes=grid)


def _day(instant: dt.datetime) -> tuple[dt.datetime, dt.datetime]:
    local = instant.astimezone(session_zone())
    start = local.replace(hour=0, minute=0, second=0, microsecond=0)
    return start.astimezone(dt.UTC), (start + dt.timedelta(days=1)).astimezone(dt.UTC)


# --- reads -----------------------------------------------------------------------------------


def _person(db: Session, dealership_id: uuid.UUID, user_id: uuid.UUID) -> Resource | None:
    return db.scalar(
        select(Resource).where(
            Resource.tenant_id == dealership_id,
            Resource.kind == ResourceKind.PERSON,
            Resource.user_id == user_id,
            Resource.is_active.is_(True),
        )
    )


def _work_of_day(db: Session, dealership_id: uuid.UUID, day: tuple[dt.datetime, dt.datetime], *where: Any) -> list[Booking]:
    return list(
        db.scalars(
            select(Booking)
            .where(
                Booking.tenant_id == dealership_id,
                Booking.kind == BookingKind.WORK,
                Booking.status == BookingStatus.BOOKED,
                Booking.starts_at < day[1],
                Booking.ends_at > day[0],
                *where,
            )
            .order_by(Booking.starts_at, Booking.id)
        )
    )


def _his_booking(
    db: Session, dealership_id: uuid.UUID, *, person: Resource, reference_id: uuid.UUID, job_id: uuid.UUID,
    at: dt.datetime,
) -> Booking | None:
    holding = select(BookingResource.booking_id).where(BookingResource.resource_id == person.id)
    for booking in _work_of_day(
        db, dealership_id, _day(at), Booking.reference_id == reference_id, Booking.job_id == job_id,
        Booking.id.in_(holding),
    ):
        if booking.ends_at > at:
            return booking
    return None


def _car_workplace(db: Session, dealership_id: uuid.UUID, *, vehicle_id: uuid.UUID, at: dt.datetime) -> uuid.UUID | None:
    """The workplace the car stands at that day: its work booking holding `at`, else the nearest."""

    bookings = _work_of_day(db, dealership_id, _day(at), Booking.vehicle_id == vehicle_id)
    if not bookings:
        return None

    def distance(booking: Booking) -> dt.timedelta:
        if booking.starts_at <= at < booking.ends_at:
            return dt.timedelta(0)
        return min(abs(booking.starts_at - at), abs(booking.ends_at - at))

    nearest = min(bookings, key=lambda b: (distance(b), b.starts_at, b.id))
    held = rules.resources_of(db, [nearest.id])[nearest.id]
    return rules.workplace_of(held)


def _resources(db: Session, ids: Sequence[uuid.UUID]) -> list[Resource]:
    rows = {r.id: r for r in db.scalars(select(Resource).where(Resource.id.in_(list(ids))))}
    return [rows[i] for i in ids]


def _ceil_at_workplace(db: Session, dealership_id: uuid.UUID, resources: Sequence[Resource], at: dt.datetime) -> dt.datetime:
    """`at` rounded up to the grid (O6) at the booking's workplace; without O6 there, `at` itself —
    ending only frees time, so it never refuses for a setting (a person moved elsewhere does not
    change the workplace's grid)."""

    workplace = next((r for r in resources if r.kind is ResourceKind.WORKPLACE), None)
    if workplace is None:
        return at
    try:
        return _ceil(at, grid_minutes(db, dealership_id=dealership_id, location_id=workplace.location_id))
    except ConflictError:
        return at


# --- the writes ------------------------------------------------------------------------------


def _shape_mark(resources: Sequence[Resource]) -> tuple[ReplanCause, uuid.UUID] | None:
    """What `book`/`move` refuse at the shape stage, as a mark: a deactivated resource
    (`resource_deactivated`), or a person at another location than the workplace
    (`resource_moved`), naming the resource."""

    inactive = [r for r in resources if not r.is_active]
    if inactive:
        return ReplanCause.RESOURCE_DEACTIVATED, inactive[0].id
    workplace = next((r for r in resources if r.kind is ResourceKind.WORKPLACE), None)
    elsewhere = [r for r in resources if workplace is not None and r.location_id != workplace.location_id]
    if elsewhere:
        return ReplanCause.RESOURCE_MOVED, elsewhere[0].id
    return None


_Mark = tuple[ReplanCause, uuid.UUID | None, uuid.UUID | None, dt.datetime]


def _mark_of(booking: Booking) -> _Mark | None:
    if booking.replan_cause is None or booking.replan_since is None:
        return None
    return (
        booking.replan_cause, booking.replan_caused_by_booking_id, booking.replan_caused_by_resource_id,
        booking.replan_since,
    )


def _still_true(
    db: Session, booking: Booking, *, resources: Sequence[Resource], previous: _Mark
) -> tuple[ReplanCause, uuid.UUID | None, uuid.UUID | None] | None:
    """A mark the booking had before the move that the move does not undo: a block that still
    hits it (`blocked`), a slot it still lies outside (`outside_drop_off_pick_up`). A desk's
    «neu einplanen» is never cleared by a clock start while its cause stands. `person_absent` does not
    stand: the one person of a booking that moves whole is the one who has just started, and his
    absence is kept as a warning overruled by the clock start."""

    cause, by_booking, _by_resource, _since = previous
    if cause is ReplanCause.BLOCKED and by_booking is not None:
        block = db.get(Booking, by_booking)
        if (
            block is not None and block.status is BookingStatus.BOOKED
            and block.starts_at < booking.ends_at and booking.starts_at < block.ends_at
            and set(resource_ids_of(db, block.id)) & {r.id for r in resources}
        ):
            return previous[:3]
    if cause is ReplanCause.OUTSIDE_DROP_OFF_PICK_UP and booking.reference_id is not None:
        slot = rules.work_outside_slots(db, dealership_id=booking.tenant_id, reference_id=booking.reference_id).get(
            booking.id
        )
        if slot is not None:
            return (cause, slot, None)
    return None


def _judge_and_record(
    db: Session, booking: Booking, *, resources: Sequence[Resource], actor_id: uuid.UUID, change: BookingChange,
    now: dt.datetime, previous: _Mark | None = None,
) -> tuple[frozenset[Any], Booking | None]:
    """Judges the booking as written. What `book`/`move` would refuse marks it «neu einplanen»:
    first a shape fault (a deactivated resource, a person at another location), else the first
    refusal's cause, naming the booking in the way. The warnings are kept as overruled by the
    clock start. Answers the overruled codes and the booking marked, if any; `mark` moves the
    booking's version once."""

    verdict = rules.judge(
        db,
        rules.Candidate(
            dealership_id=booking.tenant_id,
            kind=BookingKind.WORK,
            starts_at=booking.starts_at,
            ends_at=booking.ends_at,
            resources=tuple(rules.ResourceFacts(id=r.id, kind=r.kind) for r in resources),
            vehicle_id=booking.vehicle_id,
            reference_id=booking.reference_id,
            job_id=booking.job_id,
            replaces_booking_id=booking.id,
        ),
    )
    # Precedence: a shape fault; else a desk's mark that still holds (a marked booking keeps its
    # first cause, `planning.md`); else the first refusal the move ran into.
    wanted: tuple[ReplanCause, uuid.UUID | None, uuid.UUID | None] | None = None
    shape = _shape_mark(resources)
    if shape is not None:
        wanted = (shape[0], None, shape[1])
    if wanted is None and previous is not None:
        wanted = _still_true(db, booking, resources=resources, previous=previous)
    if wanted is None and verdict.refusals:
        refusal = verdict.refusals[0]
        wanted = (_REFUSAL_CAUSE[refusal.reason], refusal.booking_ids[0], None)
    marked = None
    if wanted is not None and previous is not None and wanted == previous[:3]:
        # The same mark as before the move: it stays, since when it stood (no new audit row, no fact).
        booking.replan_cause, booking.replan_caused_by_booking_id, booking.replan_caused_by_resource_id = wanted
        booking.replan_since = previous[3]
    elif wanted is not None:
        marks.mark(
            db, booking, cause=wanted[0], actor_id=actor_id, now=now, caused_by_booking_id=wanted[1],
            caused_by_resource_id=wanted[2],
        )
        marked = booking
    overruled = _b._keep_overruled(
        db, booking=booking, verdict=verdict, change=change, actor_id=actor_id, now=now,
        basis=OverruleBasis.CLOCK_START,
    )
    db.flush()
    return overruled, marked


def _new_work(
    db: Session, *, dealership_id: uuid.UUID, actor_id: uuid.UUID, start: dt.datetime, end: dt.datetime,
    resources: Sequence[Resource], reference: Reference, job: LabelledJob | LabelledId, vehicle: LabelledId,
    now: dt.datetime,
) -> Booking:
    booking = Booking(
        tenant_id=dealership_id,
        kind=BookingKind.WORK,
        status=BookingStatus.BOOKED,
        starts_at=start,
        ends_at=end,
        reference_type=reference.type,
        reference_id=reference.id,
        reference_label=_b._label(reference.label, "reference"),
        reference_label_refreshed_at=now,
        job_id=job.id,
        job_label=_b._label(job.label, "job"),
        job_label_refreshed_at=now,
        job_addition_number=addition_number_of(job),
        vehicle_id=vehicle.id,
        vehicle_label=_b._label(vehicle.label, "vehicle"),
        vehicle_label_refreshed_at=now,
        created_by=actor_id,
        updated_by=actor_id,
    )
    db.add(booking)
    db.flush()
    _b._write_resources(db, booking, resources)
    record_audit_event(
        db, entity_type=ENTITY_TYPE, entity_id=booking.id, tenant_id=dealership_id, action="create",
        actor_id=actor_id, after={**_b._audit(booking, [r.id for r in resources]), "by": "clock_start"},
    )
    return booking


def _store(
    db: Session, *, dealership_id: uuid.UUID, idempotency_key: str, path: str, body: dict[str, Any],
    stored: dict[str, Any],
) -> None:
    store_response(
        db, tenant_id=dealership_id, key=idempotency_key, path=path, body=body, response_status=200,
        response_body=stored,
    )


def _cached(
    db: Session, *, dealership_id: uuid.UUID, idempotency_key: str, path: str, body: dict[str, Any]
) -> dict[str, Any] | None:
    cached = find_cached_response(db, tenant_id=dealership_id, key=idempotency_key, path=path, body=body)
    return cached.response_body if cached is not None else None


def _record_or_none(db: Session, dealership_id: uuid.UUID, booking_id: str | None) -> BookingRecord | None:
    if booking_id is None:
        return None
    (booking,) = bookings_by_id(db, dealership_id=dealership_id, ids=[uuid.UUID(booking_id)])
    return record_of(db, booking)


def _records(db: Session, dealership_id: uuid.UUID, ids: Sequence[str]) -> tuple[BookingRecord, ...]:
    return tuple(records_of(db, bookings_by_id(db, dealership_id=dealership_id, ids=[uuid.UUID(i) for i in ids])))


@_b._own_transaction
def follow_work_start(
    db: Session,
    *,
    dealership_id: uuid.UUID,
    user_id: uuid.UUID,
    reference: Reference,
    job: LabelledJob | LabelledId,
    vehicle: LabelledId,
    started_at: dt.datetime,
    offered_minutes_left: int,
    idempotency_key: str,
) -> WorkStartOutcome:
    """Decision 43: his booking of today moves to the real start, or he is put into the plan.
    Never refuses. Commits."""

    if not _b._REFERENCE_TYPE.fullmatch(reference.type):
        raise ValueError(f"reference type {reference.type!r} is not `<context>.<entity>`")
    addition_number_of(job)  # a malformed number is refused at the door, as a blank label is
    path = "planning.follow_work_start"
    body = {
        "userId": str(user_id),
        "reference": {"type": reference.type, "id": str(reference.id)},
        "jobId": str(job.id),
        "vehicleId": str(vehicle.id),
        "startedAt": started_at.astimezone(dt.UTC).isoformat(),
        "offeredMinutesLeft": int(offered_minutes_left),
    }
    lock_bookings(db, dealership_id)
    stored = _cached(db, dealership_id=dealership_id, idempotency_key=idempotency_key, path=path, body=body)
    if stored is not None:
        return WorkStartOutcome(
            result=WorkStartResult(stored["result"]),
            booking=_record_or_none(db, dealership_id, stored.get("bookingId")),
            left=_record_or_none(db, dealership_id, stored.get("leftId")),
            marked_for_replanning=_records(db, dealership_id, stored.get("markedForReplanning", [])),
            not_planned_because=NotPlannedBecause(stored["notPlannedBecause"]) if stored.get("notPlannedBecause") else None,
        )

    def finish(outcome: WorkStartOutcome, idempotency_key: str = idempotency_key) -> WorkStartOutcome:
        _store(
            db, dealership_id=dealership_id, idempotency_key=idempotency_key, path=path, body=body,
            stored={
                "result": outcome.result.value,
                "bookingId": str(outcome.booking.id) if outcome.booking else None,
                "leftId": str(outcome.left.id) if outcome.left else None,
                "markedForReplanning": [str(r.id) for r in outcome.marked_for_replanning],
                "notPlannedBecause": outcome.not_planned_because.value if outcome.not_planned_because else None,
            },
        )
        db.commit()
        return outcome

    def not_planned(because: NotPlannedBecause) -> WorkStartOutcome:
        return finish(WorkStartOutcome(WorkStartResult.NOT_PLANNED, None, None, (), because))

    person = _person(db, dealership_id, user_id)
    if person is None:
        return not_planned(NotPlannedBecause.NO_PLANNER_PERSON)
    at = started_at.astimezone(dt.UTC)
    now = utcnow()
    actor_id = user_id

    his = _his_booking(db, dealership_id, person=person, reference_id=reference.id, job_id=job.id, at=at)
    if his is not None:
        held = resource_ids_of(db, his.id)
        resources = _resources(db, held)
        workplace = next(r for r in resources if r.kind is ResourceKind.WORKPLACE)
    else:
        workplace_id = _car_workplace(db, dealership_id, vehicle_id=vehicle.id, at=at)
        if workplace_id is None:
            return not_planned(NotPlannedBecause.NO_WORKPLACE_TODAY)
        (workplace,) = _resources(db, [workplace_id])
    # The booking stands at its workplace's location: that location must be active (as for
    # `book`/`move`), and its grid (O6) places the start (ruling 175).
    try:
        require_active_location(db, dealership_id=dealership_id, location_id=workplace.location_id)
    except UnprocessableEntityError:
        return not_planned(NotPlannedBecause.LOCATION_INACTIVE)
    try:
        grid = grid_minutes(db, dealership_id=dealership_id, location_id=workplace.location_id)
    except ConflictError:
        return not_planned(NotPlannedBecause.GRID_NOT_SET)
    start = _floor(at, grid)

    if his is not None:
        others = [r for r in resources if r.kind is ResourceKind.PERSON and r.id != person.id]
        length = his.ends_at - his.starts_at
        if not others:
            before = _b._audit(his, held)
            previous = _mark_of(his)
            his.starts_at, his.ends_at = start, start + length
            marks.clear_mark(his)
            his.updated_by = actor_id
            db.flush()
            record_audit_event(
                db, entity_type=ENTITY_TYPE, entity_id=his.id, tenant_id=dealership_id, action="update",
                actor_id=actor_id, before=before, after={**_b._audit(his, held), "by": "clock_start"},
            )
            overruled, marked = _judge_and_record(
                db, his, resources=resources, actor_id=actor_id, change=BookingChange.MOVED, now=now,
                previous=previous,
            )
            if marked is None:
                # One version step per write: `mark` took it when the booking was marked.
                his.version += 1
                db.flush()
            record = record_of(db, his)
            publish_booking_fact(db, event_type=BOOKING_MOVED_EVENT, record=record, overruled=overruled)
            published = marks.publish_marked(db, [marked] if marked else [])
            return finish(WorkStartOutcome(WorkStartResult.MOVED, record, None, published))
        # Shared: he leaves it; the colleagues' booking keeps its time.
        before = _b._audit(his, held)
        remaining = [r for r in resources if r.id != person.id]
        _b._write_resources(db, his, remaining)
        if his.replan_caused_by_resource_id == person.id:
            # Its «neu einplanen» named him (moved elsewhere, deactivated, absent): he is gone from it.
            absent = (
                marks.next_absent_person(db, his, [r.id for r in others])
                if his.replan_cause is ReplanCause.PERSON_ABSENT
                else None
            )
            if absent is None:
                marks.clear_mark(his)
            else:
                # A colleague who stays is absent too: the same mark, naming him.
                his.replan_caused_by_resource_id = absent
        his.version += 1
        his.updated_by = actor_id
        db.flush()
        record_audit_event(
            db, entity_type=ENTITY_TYPE, entity_id=his.id, tenant_id=dealership_id, action="update",
            actor_id=actor_id, before=before, after={**_b._audit(his, [r.id for r in remaining]), "by": "clock_start"},
        )
        left = record_of(db, his)
        publish_booking_fact(db, event_type=BOOKING_MOVED_EVENT, record=left)
        own = _new_work(
            db, dealership_id=dealership_id, actor_id=actor_id, start=start, end=start + length,
            resources=[workplace, person], reference=reference, job=job, vehicle=vehicle, now=now,
        )
        overruled, marked = _judge_and_record(
            db, own, resources=[workplace, person], actor_id=actor_id, change=BookingChange.BOOKED, now=now
        )
        record = record_of(db, own)
        publish_booking_fact(db, event_type=BOOKING_BOOKED_EVENT, record=record, overruled=overruled)
        published = marks.publish_marked(db, [marked] if marked else [])
        return finish(WorkStartOutcome(WorkStartResult.SPLIT_OUT, record, left, published))

    if not workplace.is_active:
        return not_planned(NotPlannedBecause.WORKPLACE_INACTIVE)
    if workplace.location_id != person.location_id:
        return not_planned(NotPlannedBecause.OTHER_LOCATION)
    steps = max(1, math.ceil(max(int(offered_minutes_left), 0) / grid))
    own = _new_work(
        db, dealership_id=dealership_id, actor_id=actor_id, start=start,
        end=start + dt.timedelta(minutes=steps * grid), resources=[workplace, person], reference=reference,
        job=job, vehicle=vehicle, now=now,
    )
    overruled, marked = _judge_and_record(
        db, own, resources=[workplace, person], actor_id=actor_id, change=BookingChange.BOOKED, now=now
    )
    record = record_of(db, own)
    publish_booking_fact(db, event_type=BOOKING_BOOKED_EVENT, record=record, overruled=overruled)
    published = marks.publish_marked(db, [marked] if marked else [])
    return finish(WorkStartOutcome(WorkStartResult.ENTERED, record, None, published))


@_b._own_transaction
def end_work_of_job(
    db: Session,
    *,
    dealership_id: uuid.UUID,
    actor_id: uuid.UUID | None,
    reference_id: uuid.UUID,
    job_id: uuid.UUID,
    at: dt.datetime,
    idempotency_key: str,
) -> WorkEndOutcome:
    """Decision 85 (Anto, 2026-11-29): the job's last labour position was done at `at`. Its work
    running then ends at `at` rounded up to the grid; work not started is released; work over is
    left. Never refuses. Commits."""

    path = "planning.end_work_of_job"
    body = {"referenceId": str(reference_id), "jobId": str(job_id), "at": at.astimezone(dt.UTC).isoformat()}
    lock_bookings(db, dealership_id)
    stored = _cached(db, dealership_id=dealership_id, idempotency_key=idempotency_key, path=path, body=body)
    if stored is not None:
        return WorkEndOutcome(
            ended=_records(db, dealership_id, stored.get("ended", [])),
            released=_records(db, dealership_id, stored.get("released", [])),
        )

    at = at.astimezone(dt.UTC)
    bookings = list(
        db.scalars(
            select(Booking)
            .where(
                Booking.tenant_id == dealership_id,
                Booking.kind == BookingKind.WORK,
                Booking.status == BookingStatus.BOOKED,
                Booking.reference_id == reference_id,
                Booking.job_id == job_id,
                Booking.ends_at > at,
            )
            .order_by(Booking.starts_at, Booking.id)
        )
    )
    now = utcnow()
    ended: list[BookingRecord] = []
    released: list[BookingRecord] = []
    for booking in bookings:
        held = resource_ids_of(db, booking.id)
        before = _b._audit(booking, held)
        if booking.starts_at >= at:
            booking.status, booking.released_at, booking.released_by = BookingStatus.RELEASED, now, actor_id
            marks.clear_mark(booking)
            booking.version += 1
            booking.updated_by = actor_id
            db.flush()
            record_audit_event(
                db, entity_type=ENTITY_TYPE, entity_id=booking.id, tenant_id=dealership_id, action="release",
                actor_id=actor_id, before=before, after={**_b._audit(booking, held), "by": "work_done"},
            )
            record = record_of(db, booking)
            publish_booking_fact(db, event_type=BOOKING_RELEASED_EVENT, record=record)
            released.append(record)
            continue
        end = _ceil_at_workplace(db, dealership_id, _resources(db, held), at)
        if end >= booking.ends_at:
            continue
        booking.ends_at = end
        marks.clear_mark(booking)
        booking.version += 1
        booking.updated_by = actor_id
        db.flush()
        record_audit_event(
            db, entity_type=ENTITY_TYPE, entity_id=booking.id, tenant_id=dealership_id, action="update",
            actor_id=actor_id, before=before, after={**_b._audit(booking, held), "by": "work_done"},
        )
        record = record_of(db, booking)
        publish_booking_fact(db, event_type=BOOKING_MOVED_EVENT, record=record)
        ended.append(record)
    _store(
        db, dealership_id=dealership_id, idempotency_key=idempotency_key, path=path, body=body,
        stored={"ended": [str(r.id) for r in ended], "released": [str(r.id) for r in released]},
    )
    db.commit()
    return WorkEndOutcome(ended=tuple(ended), released=tuple(released))
