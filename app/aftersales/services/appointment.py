"""The order's appointment in the planner (KAN-812, criteria 2, 4 and 5;
section 3.8 and 3.9; decisions 12, 19, 20, 323; ADR-047).

**Drop-off and pick-up are one fact** (decision 12): the time is the
order's, and a slot reserved in the planner carries the same time. Setting
or moving one moves the other in the same step (`set_time`):

1. the order is held (`FOR UPDATE`, If-Match checked by the route) and the
   rules of the order are judged — open, the drop-off before the pick-up;
2. **planning first**, on a session of its own (rule 12): the slot is booked
   (`planning.public.book`, no slot yet or the old one released) or moved
   (`planning.public.move`), with an idempotency key derived from the order's
   version and the request. Planning's refusal (409) and its warnings (422
   `planning_warnings_unconfirmed`, confirmed by sending them back) reach the
   caller unchanged, and the order is untouched. Work of the order the new slot
   leaves outside is marked «neu einplanen» by planning (check 19);
3. **then the order**, in its own transaction: the time and the slot's id, the
   projection of the slot and of the work planning marked, the end of an open
   no-show (a new drop-off date, decision 323), the history row;
4. should the order's write fail after planning committed, the slot is put
   back (**the compensating action**): a booked slot released, a moved one
   moved back to where it stood. A failed compensation is logged; the
   projection's consumer then makes the order follow the slot, and the nightly
   reconciliation reports any difference left.

The order's row lock is held across the planning call: no second write of
the order can land between the two steps, and planning never waits on the
order.

**«Nicht erschienen»** (`mark_no_show`; decision 323, check 21): possible once
the drop-off time has passed, only then; refused while the car is here. It
is a record of its own (`no_shows.py`), releases every booking of the order
(`booking_releases.py`) and ends with a new date, the reception or the
cancellation.

**Worked out, never stored** (`marks`; section 3.9, decision 20):
«Verspätet», «Abholung gefährdet» and «Abholung überfällig» are read from the
times, the bookings and the stay each time the order is read.
"""

from __future__ import annotations

import datetime as dt
import enum
import hashlib
import json
import logging
import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.aftersales.models.order_planning import (
    NoShowEnd,
    OrderBookingKind,
    OrderBookingStatus,
    ReleaseCause,
    ServiceOrderBooking,
    ServiceOrderNoShow,
)
from app.aftersales.models.service_order import ServiceOrder
from app.aftersales.models.service_stay import ServiceOrderStay, ServiceStay
from app.aftersales.services import booking_releases, no_shows, order_bookings, workshop_status
from app.aftersales.services.service_order import OPEN_STATES, record_order_change, refuse_frozen
from app.core.base import utcnow
from app.core.errors import ConflictError, UnprocessableEntityError
from app.planning.public import (
    BookingKind,
    BookingOutcome,
    BookingRecord,
    BookingStatus,
    ConfirmedWarning,
    Reference,
    WarningCode,
    book,
    bookings_of_reference,
    move,
    release,
)

logger = logging.getLogger(__name__)

SessionFactory = Callable[[], Session]


class SlotKind(str, enum.Enum):
    DROP_OFF = "drop_off"
    PICK_UP = "pick_up"


_BOOKING_KIND = {SlotKind.DROP_OFF: BookingKind.DROP_OFF, SlotKind.PICK_UP: BookingKind.PICK_UP}


def reference_of(order: ServiceOrder) -> Reference:
    """The order as the planner names it (rule 2: the caller's label)."""

    return Reference(type=order_bookings.REFERENCE_TYPE, id=order.id, label=f"{order.order_number} · {order.contact_label}")


def intent_of(order: ServiceOrder, body: dict[str, Any]) -> str:
    """The tail of an idempotency key (`aftersales.<action>:<intent>`): one per
    order version and request, so a retried identical request replays in
    planning and a changed one is a new write."""

    digest = hashlib.sha256(json.dumps(body, sort_keys=True, default=str).encode()).hexdigest()[:16]
    return f"{order.id}:v{order.version}:{digest}"


def _instant(value: dt.datetime) -> dt.datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise UnprocessableEntityError(
            "An appointment time is an instant with a time zone.", details={"reason": "service_order_appointment_invalid"}
        )
    return value.astimezone(dt.UTC)


def _refuse_order_of_times(order: ServiceOrder, kind: SlotKind, at: dt.datetime) -> None:
    if kind is SlotKind.DROP_OFF and order.pick_up_at is not None and at >= order.pick_up_at:
        raise UnprocessableEntityError(
            "The drop-off lies before the pick-up.", details={"reason": "service_order_appointment_order"}
        )
    if kind is SlotKind.PICK_UP and order.drop_off_at is not None and at <= order.drop_off_at:
        raise UnprocessableEntityError(
            "The pick-up lies after the drop-off.", details={"reason": "service_order_appointment_order"}
        )


def _current_slot(db: Session, order: ServiceOrder, kind: SlotKind) -> BookingRecord | None:
    """The order's slot of this kind, as planning holds it now — None once released."""

    booking_id = order.drop_off_booking_id if kind is SlotKind.DROP_OFF else order.pick_up_booking_id
    if booking_id is None:
        return None
    for record in bookings_of_reference(db, dealership_id=order.tenant_id, reference_id=order.id):
        if record.id == booking_id:
            return record
    return None


def _holds(booking: BookingRecord, at: dt.datetime) -> bool:
    """The booking planning answered with holds the time asked for."""

    return booking.status is BookingStatus.BOOKED and booking.starts_at == at


def _confirm_all(details: dict[str, Any]) -> list[ConfirmedWarning]:
    return [
        ConfirmedWarning(
            code=WarningCode(w["code"]),
            resource_id=uuid.UUID(w["resourceId"]) if w.get("resourceId") else None,
            against_booking_id=uuid.UUID(w["againstBookingId"]) if w.get("againstBookingId") else None,
        )
        for w in details.get("warnings", [])
    ]


def _compensate(
    session_factory: SessionFactory,
    *,
    order: ServiceOrder,
    actor_id: uuid.UUID,
    outcome: BookingOutcome,
    before: BookingRecord | None,
    intent: str,
) -> None:
    """Puts the slot back after the order's write failed: a new slot released, a
    moved one moved back (its place was accepted before; its warnings, listed
    again, are confirmed once). Never raises."""

    # One undo per booking version: a booking redone after an earlier compensation (a retry)
    # is undone under its own key, never answered with the earlier undo's replay.
    undo = f"{outcome.booking.id}:v{outcome.booking.version}:{intent}"
    session = session_factory()
    try:
        if before is None:
            release(
                session,
                dealership_id=order.tenant_id,
                actor_id=actor_id,
                booking_id=outcome.booking.id,
                expected_version=outcome.booking.version,
                idempotency_key=f"aftersales.appointment.compensate:{undo}",
            )
            return
        kwargs: dict[str, Any] = {
            "dealership_id": order.tenant_id,
            "actor_id": actor_id,
            "booking_id": before.id,
            "expected_version": outcome.booking.version,
            "starts_at": before.starts_at,
            "resource_ids": [r.resource_id for r in before.resources],
        }
        try:
            move(session, **kwargs, idempotency_key=f"aftersales.appointment.compensate:{undo}")
        except UnprocessableEntityError as exc:
            details = exc.details or {}
            if details.get("reason") != "planning_warnings_unconfirmed":
                raise
            move(
                session,
                **kwargs,
                confirmed_warnings=_confirm_all(details),
                idempotency_key=f"aftersales.appointment.compensate_confirmed:{undo}",
            )
    except Exception as exc:  # noqa: BLE001 — logged; the consumer and reconciliation are the backstop
        session.rollback()
        logger.error(
            "service_order_appointment_compensation_failed",
            extra={"serviceOrderId": str(order.id), "bookingId": str(outcome.booking.id), "error": type(exc).__name__},
        )
    finally:
        session.close()


def set_time(
    db: Session,
    *,
    order: ServiceOrder,
    kind: SlotKind,
    at: dt.datetime,
    resource_ids: Sequence[uuid.UUID],
    confirmed_warnings: Sequence[ConfirmedWarning],
    actor_id: uuid.UUID,
    session_factory: SessionFactory,
) -> None:
    """Sets or moves the drop-off or the pick-up time and its slot as one fact
    (decision 12). The caller holds the order's row (If-Match checked). Commits."""

    refuse_frozen(order)
    at = _instant(at)
    if not resource_ids:
        raise UnprocessableEntityError(
            "A drop-off or pick-up slot holds at least one resource.",
            details={"reason": "service_order_appointment_needs_resource"},
        )
    _refuse_order_of_times(order, kind, at)
    before_slot = _current_slot(db, order, kind)
    body = {
        "kind": kind.value,
        "at": at.isoformat(),
        # A move is judged against the slot's version: a slot moved back by a compensation is a new move.
        "slotVersion": before_slot.version if before_slot is not None else None,
        "resourceIds": sorted(str(r) for r in resource_ids),
        "confirmedWarnings": sorted(
            [w.code.value, str(w.resource_id or ""), str(w.against_booking_id or "")] for w in confirmed_warnings
        ),
    }
    intent = intent_of(order, body)

    def call(slot: BookingRecord | None, idempotency_key: str) -> BookingOutcome:
        planning_session = session_factory()
        try:
            if slot is not None:
                return move(
                    planning_session,
                    dealership_id=order.tenant_id,
                    actor_id=actor_id,
                    booking_id=slot.id,
                    expected_version=slot.version,
                    starts_at=at,
                    resource_ids=list(resource_ids),
                    confirmed_warnings=confirmed_warnings,
                    idempotency_key=idempotency_key,
                )
            return book(
                planning_session,
                dealership_id=order.tenant_id,
                actor_id=actor_id,
                kind=_BOOKING_KIND[kind],
                starts_at=at,
                ends_at=None,
                resource_ids=list(resource_ids),
                reference=reference_of(order),
                confirmed_warnings=confirmed_warnings,
                idempotency_key=idempotency_key,
            )
        finally:
            planning_session.close()

    outcome = call(before_slot, f"aftersales.appointment:{intent}")
    if not _holds(outcome.booking, at):
        # A replay of an attempt whose order write failed and was compensated (the slot
        # released, or moved back): the order's version did not move, so the key is the same.
        # The slot is booked again — or moved again from where it stands — under a key of its own.
        again = outcome.booking if outcome.booking.status is BookingStatus.BOOKED else None
        outcome = call(again, f"aftersales.appointment.again:{intent}:{uuid.uuid4().hex}")

    # The order's write runs in a savepoint: should it fail, the slot is put back while the order's
    # row lock is still held, so no second write of the order can step in between (KAN-812 review).
    def compensate() -> None:
        _compensate(session_factory, order=order, actor_id=actor_id, outcome=outcome, before=before_slot, intent=intent)

    try:
        with db.begin_nested():
            previous = order.drop_off_at if kind is SlotKind.DROP_OFF else order.pick_up_at
            if kind is SlotKind.DROP_OFF:
                order.drop_off_at = outcome.booking.starts_at
                order.drop_off_booking_id = outcome.booking.id
                no_shows.end_open(db, order, reason=NoShowEnd.NEW_DATE, actor_id=actor_id)
            else:
                order.pick_up_at = outcome.booking.starts_at
                order.pick_up_booking_id = outcome.booking.id
            order_bookings.apply_records(db, order, [outcome.booking, *outcome.marked_for_replanning])
            record_order_change(
                db,
                order,
                action="service_order_appointment_set",
                actor_id=actor_id,
                before={"kind": kind.value, "at": previous.isoformat() if previous else None},
                after={
                    "kind": kind.value,
                    "at": outcome.booking.starts_at.isoformat(),
                    "bookingId": str(outcome.booking.id),
                    "resources": [r.label for r in outcome.booking.resources],
                    "markedForReplanning": [str(r.id) for r in outcome.marked_for_replanning],
                    "overruledWarnings": sorted({w.code.value for w in outcome.booking.overruled_warnings}),
                },
            )
    except BaseException:
        compensate()
        db.rollback()
        raise
    try:
        db.commit()
    except BaseException:
        db.rollback()
        compensate()
        raise


# --- «Nicht erschienen» -----------------------------------------------------------------------


def _car_here(db: Session, order: ServiceOrder) -> bool:
    return any(stay.departed_at is None for stay in workshop_status.stays_of(db, order.id))


class NoShowRefusal(str, enum.Enum):
    """Why «Nicht erschienen» cannot be marked now (check 21)."""

    NO_APPOINTMENT = "service_order_no_show_no_appointment"
    TOO_EARLY = "service_order_no_show_too_early"
    CAR_HERE = "service_order_no_show_car_here"
    ALREADY_MARKED = "service_order_no_show_already_marked"


def no_show_refusals(db: Session, orders: Sequence[ServiceOrder], *, now: dt.datetime | None = None) -> dict[uuid.UUID, str | None]:
    """`no_show_refusal` for a page of orders in three reads, and `service_order_frozen` for a
    frozen one — what the row menu of the list and of the order page disables «Nicht erschienen» with
    (ADR-061: the same item, the same reason, on both)."""

    now = now or utcnow()
    ids = [order.id for order in orders]
    here = set(
        db.scalars(
            select(ServiceOrderStay.service_order_id)
            .join(ServiceStay, ServiceStay.id == ServiceOrderStay.stay_id)
            .where(ServiceOrderStay.service_order_id.in_(ids), ServiceStay.departed_at.is_(None))
        )
    ) if ids else set()
    marked = set(
        db.scalars(
            select(ServiceOrderNoShow.service_order_id).where(
                ServiceOrderNoShow.service_order_id.in_(ids), ServiceOrderNoShow.ended_at.is_(None)
            )
        )
    ) if ids else set()

    def one(order: ServiceOrder) -> str | None:
        if order.state not in OPEN_STATES:
            return "service_order_frozen"
        if order.drop_off_at is None:
            return NoShowRefusal.NO_APPOINTMENT.value
        if now < order.drop_off_at:
            return NoShowRefusal.TOO_EARLY.value
        if order.id in here:
            return NoShowRefusal.CAR_HERE.value
        if order.id in marked:
            return NoShowRefusal.ALREADY_MARKED.value
        return None

    return {order.id: one(order) for order in orders}


_NO_SHOW_MESSAGES = {
    NoShowRefusal.NO_APPOINTMENT: "The order has no drop-off time, so nobody can have missed it.",
    NoShowRefusal.TOO_EARLY: "The drop-off time has not passed yet.",
    NoShowRefusal.CAR_HERE: "The car is here.",
    NoShowRefusal.ALREADY_MARKED: "The order is already marked «Nicht erschienen».",
}


def no_show_refusal(db: Session, order: ServiceOrder, *, now: dt.datetime | None = None) -> NoShowRefusal | None:
    """Why «Nicht erschienen» cannot be marked now, or None (check 21: not
    offered before the appointment time)."""

    now = now or utcnow()
    if order.drop_off_at is None:
        return NoShowRefusal.NO_APPOINTMENT
    if now < order.drop_off_at:
        return NoShowRefusal.TOO_EARLY
    if _car_here(db, order):
        return NoShowRefusal.CAR_HERE
    if no_shows.open_no_show(db, order.id) is not None:
        return NoShowRefusal.ALREADY_MARKED
    return None


def mark_no_show(db: Session, *, order: ServiceOrder, actor_id: uuid.UUID, session_factory: SessionFactory) -> None:
    """D16 «Nicht erschienen» (decision 323): the order carries the mark and its
    bookings are released. The caller holds the order's row. Commits."""

    refuse_frozen(order)
    reason = no_show_refusal(db, order)
    if reason is not None:
        raise ConflictError(_NO_SHOW_MESSAGES[reason], details={"reason": reason.value})
    assert order.drop_off_at is not None
    now = utcnow()
    record = ServiceOrderNoShow(
        tenant_id=order.tenant_id,
        service_order_id=order.id,
        missed_drop_off_at=order.drop_off_at,
        marked_at=now,
        marked_by=actor_id,
        created_by=actor_id,
        updated_by=actor_id,
    )
    db.add(record)
    db.flush()
    decided = booking_releases.decide(
        db, order=order, cause=ReleaseCause.NO_SHOW, actor_id=actor_id, not_started_only=False
    )
    record_order_change(
        db,
        order,
        action="service_order_no_show_marked",
        actor_id=actor_id,
        after={
            "noShowId": str(record.id),
            "missedDropOffAt": order.drop_off_at.isoformat(),
            "bookingsReleased": [str(row.booking_id) for row in decided],
        },
    )
    db.commit()
    booking_releases.carry_out(session_factory, [row.id for row in decided])


# --- worked out on read (section 3.9) -----------------------------------------------------------


@dataclass(frozen=True)
class AppointmentMarks:
    """Decision 20, worked out each time the order is read; nothing stores them."""

    # The latest end of the order's booked work: «fertig laut Plan».
    planned_finish_at: dt.datetime | None
    # The drop-off time has passed, the car is not here and no no-show is marked.
    late: bool
    # The pick-up is still ahead and the plan does not hold it: work booked to end after
    # it, or work of the order marked «neu einplanen».
    pick_up_at_risk: bool
    # The pick-up time has passed and the car is still here.
    pick_up_overdue: bool


def marks(
    *,
    order: ServiceOrder,
    bookings: Sequence[ServiceOrderBooking],
    car_here: bool,
    car_left: bool,
    no_show_open: bool,
    now: dt.datetime,
) -> AppointmentMarks:
    work = [
        b for b in bookings if b.kind is OrderBookingKind.WORK and b.status is OrderBookingStatus.BOOKED
    ]
    finish = max((b.ends_at for b in work), default=None)
    is_open = order.state in OPEN_STATES
    late = bool(
        is_open and order.drop_off_at is not None and order.drop_off_at <= now
        and not car_here and not car_left and not no_show_open
    )
    at_risk = bool(
        is_open and order.pick_up_at is not None and order.pick_up_at > now
        and ((finish is not None and finish > order.pick_up_at) or any(b.replan_cause for b in work))
    )
    overdue = bool(order.pick_up_at is not None and order.pick_up_at <= now and car_here)
    return AppointmentMarks(planned_finish_at=finish, late=late, pick_up_at_risk=at_risk, pick_up_overdue=overdue)
