"""The one write path of the planner's bookings (KAN-808 PR-1c; ADR-221):
book, move, release, block, and «the bookings of reference R».

Every write, in this order:

1. takes the Betrieb's booking lock (ADR-221 (1)) — before anything else, so
   a replayed key and two writers racing on one key are judged one after the
   other;
2. replays its idempotency key, if it was seen (the booking as it now
   stands);
3. loads the resources inside the Betrieb (another Betrieb's or none: 404);
4. checks the booking's shape (422): a work booking holds exactly one
   workplace and zero or more people, for a job on a car of a reference; a
   drop-off or pick-up slot one or more resources for a reference; a block one
   or more resources, its reason (ADR-518; «Sonstiges» when none is named) and
   an optional note of at most 200 characters (Anto, 2026-11-25). The resources are active and at one location, and that
   location is active;
5. reads O6 and O7 at that location (`planner_settings`): work and slots start
   and end on the grid, a slot is O7 long; a block reads neither;
6. judges (`booking_rules.judge`) — not a block: a block is always possible;
7. raises the first refusal (409, with the bookings in the way);
8. refuses a warning not confirmed (422 `planning_warnings_unconfirmed`,
   listing every warning and the unconfirmed ones), until the caller re-sends
   each warning it was shown (`ConfirmedWarning`: code, resource, the booking
   it is against). Confirmation is per warning, not per code (T2): a warning
   that appears between the two calls — of a code already confirmed too — is
   never overruled silently;
9. writes the booking, its resources, each overruled warning twice (a row on
   the booking and an audit row; ADR-221 (6)) and the booking's audit row;
10. marks what the write left in the wrong place «neu einplanen»: the
    bookings a block (booked or moved) newly hits (cause `blocked`), the work
    of R that a booked or moved slot newly leaves outside it (cause
    `outside_drop_off_pick_up`). What was already in the wrong place before
    the write — booked knowingly against a warning — is not marked again.
    Each marked booking gets `version + 1`, an audit row and its own event;
11. publishes the events (`booking_facts`);
12. stores the idempotency record and commits — the commit home of
    `planning.public`'s writes (ADR-047 pattern B).

A refused write rolls its own transaction back before the refusal reaches
the caller, so the Betrieb's booking lock is never held past the call.

A move takes the booking's version (a stale one is the core 409), refuses a
released booking (409 `planning_booking_released`), and clears the
booking's «neu einplanen» mark. Without a new end, a slot is O7 long again
and work or a block keeps its length. A release frees what the booking
holds; nothing is unmarked by it.

The marking itself — what stood in the wrong place before a write, what it
newly put there, and a resource's bookings when it is deactivated — lives in
`booking_marks.py`, which never commits.
"""

from __future__ import annotations

import datetime as dt
import functools
import re
import uuid
from collections.abc import Callable, Collection, Sequence
from dataclasses import dataclass
from typing import Any, ParamSpec, TypeVar

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.audit import record_audit_event
from app.core.base import utcnow
from app.core.concurrency import check_version
from app.core.errors import ConflictError, NotFoundError, UnprocessableEntityError
from app.core.idempotency import find_cached_response, store_response
from app.core.relative_dates import session_zone
from app.planning.models.booking import (
    NOTE_LENGTH,
    BlockReason,
    Booking,
    BookingChange,
    BookingKind,
    BookingResource,
    BookingStatus,
    OverruleBasis,
    OverruledWarning,
    WarningCode,
)
from app.planning.models.resource import LABEL_LENGTH, Resource, ResourceKind
from app.planning.services import booking_marks as marks
from app.planning.services import booking_rules as rules
from app.planning.services.booking_facts import (
    BOOKING_BOOKED_EVENT,
    BOOKING_MOVED_EVENT,
    BOOKING_RELEASED_EVENT,
    publish_booking_fact,
)
from app.planning.services.booking_marks import ENTITY_TYPE, SLOTS
from app.planning.services.booking_records import (
    BookingOutcome,
    BookingRecord,
    ConfirmedWarning,
    LabelledId,
    LabelledJob,
    Reference,
    addition_number_of,
    bookings_by_id,
    job_body,
    record_of,
    records_of,
    resource_ids_of,
)
from app.planning.services.locks import lock_bookings
from app.planning.services.planner_settings import grid_minutes, slot_minutes
from app.planning.services.platform_refs import actor_name_for, require_active_location

_REFERENCE_TYPE = re.compile(r"[a-z][a-z0-9_]*\.[a-z][a-z0-9_]*")

_REFUSAL_MESSAGES = {
    rules.CAR_AT_ANOTHER_WORKPLACE: "The car is at another workplace at that time.",
    rules.WORKPLACE_TAKEN: "Another car is at this workplace at that time.",
    rules.PERSON_TWICE_ON_JOB: "This person is already on this job at that time.",
}


# --- refusals -------------------------------------------------------------------------------


def _refuse(reason: str, message: str, **details: Any) -> UnprocessableEntityError:
    return UnprocessableEntityError(message, details={"reason": reason, **details})


def _instant(value: dt.datetime, field: str) -> dt.datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise _refuse("planning_interval_invalid", "A booking's times are instants with a time zone.", field=field)
    return value.astimezone(dt.UTC)


def _raise_refusal(verdict: rules.Verdict) -> None:
    if not verdict.refusals:
        return
    first = verdict.refusals[0]
    details: dict[str, Any] = {"reason": first.reason, "bookingIds": [str(i) for i in first.booking_ids]}
    if first.resource_id is not None:
        details["resourceId"] = str(first.resource_id)
    raise ConflictError(_REFUSAL_MESSAGES[first.reason], details=details)


def _warning_body(warning: rules.BookingWarning) -> dict[str, str | None]:
    return {
        "code": warning.code.value,
        "resourceId": str(warning.resource_id) if warning.resource_id else None,
        "againstBookingId": str(warning.against_booking_id) if warning.against_booking_id else None,
    }


def _warning_key(warning: rules.BookingWarning | ConfirmedWarning) -> tuple[WarningCode, uuid.UUID | None, uuid.UUID | None]:
    return (WarningCode(warning.code), warning.resource_id, warning.against_booking_id)


def _refuse_unconfirmed(verdict: rules.Verdict, confirmed: Collection[ConfirmedWarning]) -> None:
    shown = {_warning_key(warning) for warning in confirmed}
    unconfirmed = [warning for warning in dict.fromkeys(verdict.warnings) if _warning_key(warning) not in shown]
    if unconfirmed:
        raise _refuse(
            "planning_warnings_unconfirmed",
            "The booking warns; book it anyway by confirming every warning.",
            codes=sorted(code.value for code in verdict.warning_codes),
            unconfirmed=[_warning_body(warning) for warning in unconfirmed],
            warnings=[_warning_body(warning) for warning in verdict.warnings],
        )


def _confirmed_body(confirmed: Collection[ConfirmedWarning]) -> list[list[str | None]]:
    """The confirmations as the idempotency record compares them, in one order."""

    return sorted(
        [
            WarningCode(warning.code).value,
            str(warning.resource_id) if warning.resource_id else None,
            str(warning.against_booking_id) if warning.against_booking_id else None,
        ]
        for warning in dict.fromkeys(confirmed)
    )


# --- reads ----------------------------------------------------------------------------------


def _load_resources(db: Session, dealership_id: uuid.UUID, resource_ids: Sequence[uuid.UUID]) -> list[Resource]:
    wanted = list(dict.fromkeys(resource_ids))
    if not wanted:
        return []
    found = {
        resource.id: resource
        for resource in db.scalars(
            select(Resource)
            .where(Resource.tenant_id == dealership_id, Resource.id.in_(wanted))
            .execution_options(populate_existing=True)
        )
    }
    if len(found) != len(wanted):
        raise NotFoundError("A resource was not found.")
    return [found[resource_id] for resource_id in wanted]


def _booking_or_404(db: Session, dealership_id: uuid.UUID, booking_id: uuid.UUID) -> Booking:
    booking = db.scalar(
        select(Booking)
        .where(Booking.id == booking_id, Booking.tenant_id == dealership_id)
        .execution_options(populate_existing=True)
    )
    if booking is None:
        raise NotFoundError("The booking was not found.")
    return booking


def bookings_of_reference(
    db: Session, *, dealership_id: uuid.UUID, reference_id: uuid.UUID, include_released: bool = False
) -> list[BookingRecord]:
    """Reference R's bookings in the Betrieb, by start. A read; it writes nothing."""

    stmt = select(Booking).where(Booking.tenant_id == dealership_id, Booking.reference_id == reference_id)
    if not include_released:
        stmt = stmt.where(Booking.status == BookingStatus.BOOKED)
    return records_of(db, list(db.scalars(stmt.order_by(Booking.starts_at, Booking.id))))


# --- the shape, the place and the time ------------------------------------------------------


@dataclass(frozen=True)
class _Shape:
    resources: tuple[Resource, ...]
    location_id: uuid.UUID


def _shape(
    db: Session,
    *,
    dealership_id: uuid.UUID,
    kind: BookingKind,
    resources: Sequence[Resource],
    has_reference: bool,
    has_job: bool,
    has_vehicle: bool,
) -> _Shape:
    if kind is BookingKind.WORK:
        workplaces = [resource for resource in resources if resource.kind is ResourceKind.WORKPLACE]
        if len(workplaces) != 1:
            raise _refuse(
                "planning_work_needs_one_workplace", "Work holds exactly one workplace, and people as needed."
            )
        if not (has_job and has_vehicle):
            raise _refuse("planning_work_needs_job_and_vehicle", "Work is booked for a job on a car.")
    elif not resources:
        raise _refuse("planning_booking_needs_a_resource", "A slot or a block holds at least one resource.")
    if kind is not BookingKind.BLOCK and not has_reference:
        raise _refuse("planning_booking_needs_reference", "Work and a drop-off or pick-up slot are booked for a reference.")
    inactive = [resource for resource in resources if not resource.is_active]
    if inactive:
        raise _refuse(
            "planning_resource_inactive",
            "A deactivated resource cannot be booked.",
            resourceIds=[str(resource.id) for resource in inactive],
        )
    locations = {resource.location_id for resource in resources}
    if len(locations) != 1:
        raise _refuse(
            "planning_resources_at_several_locations",
            "A booking's resources are at one location.",
            locationIds=sorted(str(location) for location in locations),
        )
    (location_id,) = locations
    require_active_location(db, dealership_id=dealership_id, location_id=location_id)
    return _Shape(resources=tuple(resources), location_id=location_id)


def _on_grid(instant: dt.datetime, grid: int) -> bool:
    local = instant.astimezone(session_zone())
    return local.second == 0 and local.microsecond == 0 and (local.hour * 60 + local.minute) % grid == 0


def _times(
    db: Session,
    *,
    dealership_id: uuid.UUID,
    location_id: uuid.UUID,
    kind: BookingKind,
    starts_at: dt.datetime,
    ends_at: dt.datetime | None,
    keep: dt.timedelta | None = None,
) -> tuple[dt.datetime, dt.datetime]:
    """The interval to book: a slot is O7 long; work and a block end where the
    caller says, or keep their length (`keep`, a move); work and slots are on
    the O6 grid, a block on any minute."""

    start = _instant(starts_at, "startsAt")
    grid = grid_minutes(db, dealership_id=dealership_id, location_id=location_id) if kind is not BookingKind.BLOCK else None
    if kind in SLOTS:
        minutes = slot_minutes(db, dealership_id=dealership_id, location_id=location_id)
        end = start + dt.timedelta(minutes=minutes)
        if ends_at is not None and _instant(ends_at, "endsAt") != end:
            raise _refuse(
                "planning_slot_length_fixed",
                "A drop-off or pick-up slot is as long as the business's slot length.",
                slotMinutes=minutes,
            )
    elif ends_at is not None:
        end = _instant(ends_at, "endsAt")
    elif keep is not None:
        end = start + keep
    else:
        raise _refuse("planning_interval_invalid", "A booking ends after it starts.", field="endsAt")
    if start >= end:
        raise _refuse("planning_interval_invalid", "A booking ends after it starts.", field="endsAt")
    if grid is not None:
        off = [field for field, instant in (("startsAt", start), ("endsAt", end)) if not _on_grid(instant, grid)]
        if off:
            raise _refuse(
                "planning_time_off_grid",
                f"Work and slots start and end on the planner's {grid}-minute grid.",
                gridMinutes=grid,
                fields=off,
            )
    return start, end


def _candidate(
    booking_kind: BookingKind,
    dealership_id: uuid.UUID,
    start: dt.datetime,
    end: dt.datetime,
    shape: _Shape,
    *,
    vehicle_id: uuid.UUID | None,
    reference_id: uuid.UUID | None,
    job_id: uuid.UUID | None,
    replaces: uuid.UUID | None = None,
) -> rules.Candidate:
    return rules.Candidate(
        dealership_id=dealership_id,
        kind=booking_kind,
        starts_at=start,
        ends_at=end,
        resources=tuple(rules.ResourceFacts(id=r.id, kind=r.kind) for r in shape.resources),
        vehicle_id=vehicle_id,
        reference_id=reference_id,
        job_id=job_id,
        replaces_booking_id=replaces,
    )


# --- writing --------------------------------------------------------------------------------


def _label(value: str, what: str) -> str:
    """A caller's label, as stored beside its id. The calling context names the
    thing (rule 2), so an empty or all-blank label is its programming error,
    refused at the door before anything is read or written."""

    cleaned = value.strip() if isinstance(value, str) else ""
    if not cleaned:
        raise ValueError(f"the {what}'s label is empty: the calling context names what it books for")
    return cleaned[:LABEL_LENGTH]


def _audit(booking: Booking, resource_ids: Sequence[uuid.UUID]) -> dict[str, Any]:
    return {
        "kind": booking.kind.value,
        "status": booking.status.value,
        "startsAt": booking.starts_at.isoformat(),
        "endsAt": booking.ends_at.isoformat(),
        "resourceIds": [str(resource_id) for resource_id in resource_ids],
        "referenceType": booking.reference_type,
        "referenceId": str(booking.reference_id) if booking.reference_id else None,
        "jobId": str(booking.job_id) if booking.job_id else None,
        "vehicleId": str(booking.vehicle_id) if booking.vehicle_id else None,
        "note": booking.note,
        "blockReason": booking.block_reason.value if booking.block_reason else None,
        "replanCause": booking.replan_cause.value if booking.replan_cause else None,
        "replanCausedByResourceId": (
            str(booking.replan_caused_by_resource_id) if booking.replan_caused_by_resource_id else None
        ),
    }


def _write_resources(db: Session, booking: Booking, resources: Sequence[Resource]) -> None:
    db.execute(delete(BookingResource).where(BookingResource.booking_id == booking.id))
    for resource in resources:
        db.add(BookingResource(tenant_id=booking.tenant_id, booking_id=booking.id, resource_id=resource.id))
    db.flush()


def _keep_overruled(
    db: Session,
    *,
    booking: Booking,
    verdict: rules.Verdict,
    change: BookingChange,
    actor_id: uuid.UUID,
    now: dt.datetime,
    basis: OverruleBasis = OverruleBasis.CONFIRMED,
) -> frozenset[WarningCode]:
    """Each warning the write was made against, twice: a row on the booking
    (the name frozen now) and an audit row (ADR-221 (6), T8). `basis` says
    whether a person confirmed it or a technician's clock start overruled it
    (KAN-814 part 2b)."""

    if not verdict.warnings:
        return frozenset()
    name = actor_name_for(db, dealership_id=booking.tenant_id, user_id=actor_id)
    for warning in dict.fromkeys(verdict.warnings):
        row = OverruledWarning(
            tenant_id=booking.tenant_id,
            booking_id=booking.id,
            code=warning.code,
            resource_id=warning.resource_id,
            against_booking_id=warning.against_booking_id,
            absence_ids=[str(absence_id) for absence_id in warning.absence_ids] or None,
            change=change,
            booked_starts_at=booking.starts_at,
            booked_ends_at=booking.ends_at,
            overruled_by=actor_id,
            overruled_by_name=name,
            overruled_at=now,
            basis=basis,
        )
        db.add(row)
        record_audit_event(
            db,
            entity_type=ENTITY_TYPE,
            entity_id=booking.id,
            tenant_id=booking.tenant_id,
            action="warning_overruled",
            actor_id=actor_id,
            after={
                "code": warning.code.value,
                "resourceId": str(warning.resource_id) if warning.resource_id else None,
                "againstBookingId": str(warning.against_booking_id) if warning.against_booking_id else None,
                "change": change.value,
                "bookedStartsAt": booking.starts_at.isoformat(),
                "bookedEndsAt": booking.ends_at.isoformat(),
                "overruledByName": name,
                "basis": basis.value,
            },
        )
    db.flush()
    return verdict.warning_codes


# --- idempotency ----------------------------------------------------------------------------


def _replay(
    db: Session, *, dealership_id: uuid.UUID, idempotency_key: str | None, path: str, body: dict[str, Any]
) -> BookingOutcome | None:
    """A key seen before returns the booking as it now stands, and what that
    write marked — never a second write."""

    if idempotency_key is None:
        return None
    cached = find_cached_response(db, tenant_id=dealership_id, key=idempotency_key, path=path, body=body)
    if cached is None:
        return None
    stored = cached.response_body
    booking = _booking_or_404(db, dealership_id, uuid.UUID(stored["bookingId"]))
    marked = bookings_by_id(
        db, dealership_id=dealership_id, ids=[uuid.UUID(i) for i in stored.get("markedForReplanning", [])]
    )
    return BookingOutcome(booking=record_of(db, booking), marked_for_replanning=tuple(records_of(db, marked)))


def _finish(
    db: Session,
    *,
    dealership_id: uuid.UUID,
    idempotency_key: str | None,
    path: str,
    body: dict[str, Any],
    outcome: BookingOutcome,
) -> BookingOutcome:
    if idempotency_key is not None:
        store_response(
            db,
            tenant_id=dealership_id,
            key=idempotency_key,
            path=path,
            body=body,
            response_status=200,
            response_body={
                "bookingId": str(outcome.booking.id),
                "markedForReplanning": [str(record.id) for record in outcome.marked_for_replanning],
            },
        )
    db.commit()
    return outcome


def _iso(value: dt.datetime | None) -> str | None:
    return value.isoformat() if value is not None else None


def _ids(values: Sequence[uuid.UUID] | None) -> list[str] | None:
    return [str(value) for value in values] if values is not None else None


# --- the writes -----------------------------------------------------------------------------

_P = ParamSpec("_P")
_R = TypeVar("_R")


def _own_transaction(write: Callable[_P, _R]) -> Callable[_P, _R]:
    """The write owns its transaction (ADR-047 pattern B): it commits it, and a
    refusal rolls it back — the booking lock with it."""

    @functools.wraps(write)
    def run(*args: _P.args, **kwargs: _P.kwargs) -> _R:
        db = args[0] if args else kwargs["db"]
        assert isinstance(db, Session)
        try:
            return write(*args, **kwargs)
        except BaseException:
            db.rollback()
            raise

    return run


@_own_transaction
def book(
    db: Session,
    *,
    dealership_id: uuid.UUID,
    actor_id: uuid.UUID,
    kind: BookingKind,
    starts_at: dt.datetime,
    ends_at: dt.datetime | None,
    resource_ids: Sequence[uuid.UUID],
    reference: Reference | None,
    job: LabelledJob | LabelledId | None = None,
    vehicle: LabelledId | None = None,
    confirmed_warnings: Collection[ConfirmedWarning] = (),
    idempotency_key: str | None,
) -> BookingOutcome:
    """Books work or a drop-off or pick-up slot (a block: `block`). A slot's
    end is None, or its start plus O7."""

    kind = BookingKind(kind)
    if kind is BookingKind.BLOCK:
        raise ValueError("a block is written by block()")
    if reference is not None and not _REFERENCE_TYPE.fullmatch(reference.type):
        raise ValueError(f"reference type {reference.type!r} is not `<context>.<entity>`")
    labels = {
        "reference": _label(reference.label, "reference") if reference else None,
        "job": _label(job.label, "job") if job else None,
        "vehicle": _label(vehicle.label, "vehicle") if vehicle else None,
    }
    path = "planning.book"
    body = {
        "kind": kind.value,
        "startsAt": _iso(starts_at),
        "endsAt": _iso(ends_at),
        "resourceIds": _ids(resource_ids),
        "reference": {"type": reference.type, "id": str(reference.id), "label": reference.label} if reference else None,
        "job": job_body(job),
        "vehicle": {"id": str(vehicle.id), "label": vehicle.label} if vehicle else None,
        "confirmedWarnings": _confirmed_body(confirmed_warnings),
    }
    lock_bookings(db, dealership_id)
    replayed = _replay(db, dealership_id=dealership_id, idempotency_key=idempotency_key, path=path, body=body)
    if replayed is not None:
        return replayed

    resources = _load_resources(db, dealership_id, resource_ids)
    shape = _shape(
        db,
        dealership_id=dealership_id,
        kind=kind,
        resources=resources,
        has_reference=reference is not None,
        has_job=job is not None,
        has_vehicle=vehicle is not None,
    )
    start, end = _times(
        db, dealership_id=dealership_id, location_id=shape.location_id, kind=kind, starts_at=starts_at, ends_at=ends_at
    )
    verdict = rules.judge(
        db,
        _candidate(
            kind,
            dealership_id,
            start,
            end,
            shape,
            vehicle_id=vehicle.id if vehicle else None,
            reference_id=reference.id if reference else None,
            job_id=job.id if job else None,
        ),
    )
    _raise_refusal(verdict)
    _refuse_unconfirmed(verdict, confirmed_warnings)

    now = utcnow()
    booking = Booking(
        tenant_id=dealership_id,
        kind=kind,
        status=BookingStatus.BOOKED,
        starts_at=start,
        ends_at=end,
        reference_type=reference.type if reference else None,
        reference_id=reference.id if reference else None,
        reference_label=labels["reference"],
        reference_label_refreshed_at=now if reference else None,
        job_id=job.id if job else None,
        job_label=labels["job"],
        job_label_refreshed_at=now if job else None,
        job_addition_number=addition_number_of(job),
        vehicle_id=vehicle.id if vehicle else None,
        vehicle_label=labels["vehicle"],
        vehicle_label_refreshed_at=now if vehicle else None,
        created_by=actor_id,
        updated_by=actor_id,
    )
    db.add(booking)
    db.flush()
    _write_resources(db, booking, shape.resources)
    overruled = _keep_overruled(db, booking=booking, verdict=verdict, change=BookingChange.BOOKED, actor_id=actor_id, now=now)
    record_audit_event(
        db,
        entity_type=ENTITY_TYPE,
        entity_id=booking.id,
        tenant_id=dealership_id,
        action="create",
        actor_id=actor_id,
        after=_audit(booking, [r.id for r in shape.resources]),
    )
    marked = marks.mark_wrong_place(db, booking, marks.WrongPlace(), actor_id=actor_id, now=now)
    record = record_of(db, booking)
    publish_booking_fact(db, event_type=BOOKING_BOOKED_EVENT, record=record, overruled=overruled)
    outcome = BookingOutcome(booking=record, marked_for_replanning=marks.publish_marked(db, marked))
    return _finish(db, dealership_id=dealership_id, idempotency_key=idempotency_key, path=path, body=body, outcome=outcome)


@_own_transaction
def block(
    db: Session,
    *,
    dealership_id: uuid.UUID,
    actor_id: uuid.UUID,
    resource_ids: Sequence[uuid.UUID],
    starts_at: dt.datetime,
    ends_at: dt.datetime,
    note: str | None = None,
    reason: BlockReason = BlockReason.OTHER,
    idempotency_key: str | None,
) -> BookingOutcome:
    """Blocks one or more resources: always possible, on any minute; the
    bookings it hits are marked «neu einplanen» (cause `blocked`). The reason
    is one of the fixed list (ADR-518), «Sonstiges» when the caller names none."""

    cleaned = note.strip() if note is not None else None
    if cleaned is not None and len(cleaned) > NOTE_LENGTH:
        raise _refuse("planning_note_too_long", f"A block's note is at most {NOTE_LENGTH} characters.", maxLength=NOTE_LENGTH)
    path = "planning.block"
    body = {
        "startsAt": _iso(starts_at),
        "endsAt": _iso(ends_at),
        "resourceIds": _ids(resource_ids),
        "note": note,
        "blockReason": reason.value,
    }
    lock_bookings(db, dealership_id)
    replayed = _replay(db, dealership_id=dealership_id, idempotency_key=idempotency_key, path=path, body=body)
    if replayed is not None:
        return replayed

    resources = _load_resources(db, dealership_id, resource_ids)
    shape = _shape(
        db,
        dealership_id=dealership_id,
        kind=BookingKind.BLOCK,
        resources=resources,
        has_reference=False,
        has_job=False,
        has_vehicle=False,
    )
    start, end = _times(
        db,
        dealership_id=dealership_id,
        location_id=shape.location_id,
        kind=BookingKind.BLOCK,
        starts_at=starts_at,
        ends_at=ends_at,
    )
    now = utcnow()
    booking = Booking(
        tenant_id=dealership_id,
        kind=BookingKind.BLOCK,
        status=BookingStatus.BOOKED,
        starts_at=start,
        ends_at=end,
        note=cleaned or None,
        block_reason=reason,
        created_by=actor_id,
        updated_by=actor_id,
    )
    db.add(booking)
    db.flush()
    _write_resources(db, booking, shape.resources)
    record_audit_event(
        db,
        entity_type=ENTITY_TYPE,
        entity_id=booking.id,
        tenant_id=dealership_id,
        action="create",
        actor_id=actor_id,
        after=_audit(booking, [r.id for r in shape.resources]),
    )
    marked = marks.mark_wrong_place(db, booking, marks.WrongPlace(), actor_id=actor_id, now=now)
    record = record_of(db, booking)
    publish_booking_fact(db, event_type=BOOKING_BOOKED_EVENT, record=record)
    outcome = BookingOutcome(booking=record, marked_for_replanning=marks.publish_marked(db, marked))
    return _finish(db, dealership_id=dealership_id, idempotency_key=idempotency_key, path=path, body=body, outcome=outcome)


def _refuse_released(booking: Booking) -> None:
    if booking.status is BookingStatus.RELEASED:
        raise ConflictError("The booking is released.", details={"reason": "planning_booking_released"})


@_own_transaction
def move(
    db: Session,
    *,
    dealership_id: uuid.UUID,
    actor_id: uuid.UUID,
    booking_id: uuid.UUID,
    expected_version: int,
    starts_at: dt.datetime,
    ends_at: dt.datetime | None = None,
    resource_ids: Sequence[uuid.UUID] | None = None,
    confirmed_warnings: Collection[ConfirmedWarning] = (),
    idempotency_key: str | None,
) -> BookingOutcome:
    """Moves a booking in time, onto other resources, or both. Judged as a
    new booking would be, against every booking but itself; clears its
    «neu einplanen» mark."""

    path = f"planning.move:{booking_id}"
    body = {
        "expectedVersion": expected_version,
        "startsAt": _iso(starts_at),
        "endsAt": _iso(ends_at),
        "resourceIds": _ids(resource_ids),
        "confirmedWarnings": _confirmed_body(confirmed_warnings),
    }
    lock_bookings(db, dealership_id)
    replayed = _replay(db, dealership_id=dealership_id, idempotency_key=idempotency_key, path=path, body=body)
    if replayed is not None:
        return replayed

    booking = _booking_or_404(db, dealership_id, booking_id)
    _refuse_released(booking)
    check_version(booking.version, expected_version, entity_name="Booking")
    held = resource_ids_of(db, booking.id)
    resources = _load_resources(db, dealership_id, resource_ids if resource_ids is not None else held)
    shape = _shape(
        db,
        dealership_id=dealership_id,
        kind=booking.kind,
        resources=resources,
        has_reference=booking.reference_id is not None,
        has_job=booking.job_id is not None,
        has_vehicle=booking.vehicle_id is not None,
    )
    start, end = _times(
        db,
        dealership_id=dealership_id,
        location_id=shape.location_id,
        kind=booking.kind,
        starts_at=starts_at,
        ends_at=ends_at,
        keep=booking.ends_at - booking.starts_at,
    )
    verdict = (
        rules.judge(
            db,
            _candidate(
                booking.kind,
                dealership_id,
                start,
                end,
                shape,
                vehicle_id=booking.vehicle_id,
                reference_id=booking.reference_id,
                job_id=booking.job_id,
                replaces=booking.id,
            ),
        )
        if booking.kind is not BookingKind.BLOCK
        else rules.Verdict(refusals=(), warnings=())
    )
    _raise_refusal(verdict)
    _refuse_unconfirmed(verdict, confirmed_warnings)

    before_wrong = marks.wrong_place(db, booking, held)
    before = _audit(booking, held)
    now = utcnow()
    booking.starts_at = start
    booking.ends_at = end
    marks.clear_mark(booking)
    booking.version += 1
    booking.updated_by = actor_id
    db.flush()
    if [r.id for r in shape.resources] != held:
        _write_resources(db, booking, shape.resources)
    overruled = _keep_overruled(db, booking=booking, verdict=verdict, change=BookingChange.MOVED, actor_id=actor_id, now=now)
    record_audit_event(
        db,
        entity_type=ENTITY_TYPE,
        entity_id=booking.id,
        tenant_id=dealership_id,
        action="update",
        actor_id=actor_id,
        before=before,
        after=_audit(booking, [r.id for r in shape.resources]),
    )
    marked = marks.mark_wrong_place(db, booking, before_wrong, actor_id=actor_id, now=now)
    record = record_of(db, booking)
    publish_booking_fact(db, event_type=BOOKING_MOVED_EVENT, record=record, overruled=overruled)
    outcome = BookingOutcome(booking=record, marked_for_replanning=marks.publish_marked(db, marked))
    return _finish(db, dealership_id=dealership_id, idempotency_key=idempotency_key, path=path, body=body, outcome=outcome)


@_own_transaction
def release(
    db: Session,
    *,
    dealership_id: uuid.UUID,
    actor_id: uuid.UUID | None,
    booking_id: uuid.UUID,
    expected_version: int,
    idempotency_key: str | None,
) -> BookingRecord:
    """Releases a booking: it holds nothing from now on, and is kept."""

    path = f"planning.release:{booking_id}"
    body = {"expectedVersion": expected_version}
    lock_bookings(db, dealership_id)
    replayed = _replay(db, dealership_id=dealership_id, idempotency_key=idempotency_key, path=path, body=body)
    if replayed is not None:
        return replayed.booking

    booking = _booking_or_404(db, dealership_id, booking_id)
    _refuse_released(booking)
    check_version(booking.version, expected_version, entity_name="Booking")
    held = resource_ids_of(db, booking.id)
    before = _audit(booking, held)
    booking.status = BookingStatus.RELEASED
    booking.released_at = utcnow()
    booking.released_by = actor_id
    marks.clear_mark(booking)
    booking.version += 1
    booking.updated_by = actor_id
    db.flush()
    record_audit_event(
        db,
        entity_type=ENTITY_TYPE,
        entity_id=booking.id,
        tenant_id=dealership_id,
        action="release",
        actor_id=actor_id,
        before=before,
        after=_audit(booking, held),
    )
    record = record_of(db, booking)
    publish_booking_fact(db, event_type=BOOKING_RELEASED_EVENT, record=record)
    outcome = BookingOutcome(booking=record, marked_for_replanning=())
    return _finish(db, dealership_id=dealership_id, idempotency_key=idempotency_key, path=path, body=body, outcome=outcome).booking


def move_order_bookings_to_vehicle(
    db: Session,
    *,
    dealership_id: uuid.UUID,
    reference_id: uuid.UUID,
    to_vehicle_id: uuid.UUID,
    vehicle_label: str | None,
    from_vehicle_ids: Collection[uuid.UUID] | None = None,
) -> int:
    """KAN-862 (ADR-242 T3): a workshop order's car got its VIN — every booking of the order that
    carries the car the order left (before the VIN: the configuration, an opaque car here) now
    carries the car's record, so the same-car rule sees one car. KAN-939: only bookings carrying
    one of `from_vehicle_ids` move, so a later writer that re-identifies an order (KAN-935: a VIN
    correction) moves the bookings of the cars it names and no others (ADR-242 T16: the order may name
    a copy of its configuration by then, its bookings still the original). A fact published before KAN-939
    names no «from»; it moves every booking of the order on another car, as before. A reference,
    not a change of the booking: no version, no fact, no history (as a label refresh). Under the
    Betrieb's booking lock, as every booking write. Flushes only (a consumer's harness commits).
    Returns the bookings moved."""

    lock_bookings(db, dealership_id)
    now = utcnow()
    on_car = (
        Booking.vehicle_id.in_(from_vehicle_ids)
        if from_vehicle_ids is not None
        else Booking.vehicle_id.is_not(None)
    )
    rows = list(
        db.scalars(
            select(Booking)
            .where(
                Booking.tenant_id == dealership_id,
                Booking.reference_id == reference_id,
                on_car,
                Booking.vehicle_id != to_vehicle_id,
            )
            .order_by(Booking.id)
            .with_for_update()
        )
    )
    for booking in rows:
        booking.vehicle_id = to_vehicle_id
        if vehicle_label:
            booking.vehicle_label = vehicle_label[:LABEL_LENGTH]
            booking.vehicle_label_refreshed_at = now
    db.flush()
    return len(rows)


_MERGE_MOVE_ROUNDS = 5


def vehicle_ids_on_bookings(db: Session) -> set[uuid.UUID]:
    """KAN-1036: every car id a booking carries, in every Betrieb, released bookings included (a
    booking keeps the car it was for). A read for the nightly repair composed in
    `app/planning_vehicle_merge.py`; planning cannot tell which of them name a merged record."""

    ids = db.scalars(select(Booking.vehicle_id).where(Booking.vehicle_id.is_not(None)).distinct()).all()
    return {vehicle_id for vehicle_id in ids if vehicle_id is not None}


def move_bookings_of_merged_vehicle(db: Session, *, from_vehicle_id: uuid.UUID, to_vehicle_id: uuid.UUID) -> int:
    """KAN-939: a vehicle record was merged — every booking carrying the merged record, in every
    Betrieb (the record is global), now carries the record the car lives on. The caller resolves
    that record (planning reads no context above it; `app/planning_vehicle_merge.py` composes it).
    Released bookings move too: a booking keeps the car it was for. One Betrieb at a time: its
    booking lock, then its rows on the merged record, read and moved under that lock — so no
    booking moves without its Betrieb's lock — and again until no Betrieb holds one (a Betrieb that
    booked the merged record meanwhile is taken on the next round). A reference, not a change of
    the booking (no version, no fact, no history); the label is left as the booking holds it.
    Flushes only. Returns the bookings moved."""

    if from_vehicle_id == to_vehicle_id:
        return 0
    moved = 0
    # A new round only when a Betrieb booked the merged record meanwhile. Its lock may sort before
    # one already held: two consumers racing over the same Betriebe can then deadlock, Postgres
    # ends one, and the outbox delivers it again. Bounded, so a writer that keeps booking the
    # merged record fails the delivery (retried, then dead-lettered with its alert) instead of
    # holding the locks for ever.
    for _ in range(_MERGE_MOVE_ROUNDS):
        holding = sorted(
            set(db.scalars(select(Booking.tenant_id).where(Booking.vehicle_id == from_vehicle_id).distinct()))
        )
        if not holding:
            return moved
        for dealership_id in holding:
            lock_bookings(db, dealership_id)
            rows = list(
                db.scalars(
                    select(Booking)
                    .where(Booking.tenant_id == dealership_id, Booking.vehicle_id == from_vehicle_id)
                    .order_by(Booking.id)
                    .with_for_update()
                )
            )
            for booking in rows:
                booking.vehicle_id = to_vehicle_id
            db.flush()
            moved += len(rows)
    raise RuntimeError(
        f"Bookings kept arriving on the merged vehicle record {from_vehicle_id} for {_MERGE_MOVE_ROUNDS} rounds."
    )
