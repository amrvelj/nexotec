"""Aftersales' projection of planning's bookings of an order (KAN-812,
criterion 6; `models/order_planning.ServiceOrderBooking`).

Planning states every change of a booking as a fact
(`planning.booking.booked`, `.moved`, `.released`, `.marked_for_replanning`,
one payload shape); Aftersales keeps what it needs of the bookings whose
reference is one of its orders — kind, state, time, resources, «neu
einplanen» — and planning never calls Aftersales (ADR-211). This module is
the projection's one writer, fed from two places:

- the consumers (`consumers.py`) of the four facts — the backstop, and the
  way a change made on the planner page (PL2) reaches the order;
- the order's own calls into `planning.public` (`appointment.py`,
  `order_work.py`, `booking_releases.py`), which apply the `BookingRecord`
  planning handed back, in the order's transaction, so the planning tab is
  current at once.

**A newer version wins.** A fact or record applies only when its `version`
is newer than the row's `booking_version`: a redelivered or late fact
changes nothing, whichever path got there first.

The consumers' side — a fact applied, and the order's time following its
own slot moved on the planner page — is `planner_follow.py`.

Lock order: the order's row first (`FOR UPDATE`), then the projection row —
the same order every write path takes.
"""

from __future__ import annotations

import datetime as dt
import uuid
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Any

from sqlalchemy import exists, select
from sqlalchemy.orm import Session

from app.aftersales.models.order_planning import (
    OrderBookingKind,
    OrderBookingStatus,
    ServiceOrderBooking,
)
from app.aftersales.models.service_order import ServiceOrder
from app.core.outbox_model import OutboxMessage
from app.planning.public import BookingRecord

# The reference type an order's bookings carry in the planner.
REFERENCE_TYPE = "aftersales.order"

# The bookings that plan an order (KAN-950; Anto, 2026-12-25): its drop-off, or work on one of its
# groups. The pick-up alone does not.
PLANNING_KINDS = (OrderBookingKind.DROP_OFF, OrderBookingKind.WORK)


@dataclass(frozen=True)
class BookingState:
    """One version of a planning booking, as a fact or a record states it."""

    booking_id: uuid.UUID
    tenant_id: uuid.UUID
    order_id: uuid.UUID
    job_id: uuid.UUID | None
    kind: OrderBookingKind
    status: OrderBookingStatus
    starts_at: dt.datetime
    ends_at: dt.datetime
    resources: tuple[dict[str, Any], ...]
    replan_cause: str | None
    replan_since: dt.datetime | None
    version: int


def state_of_record(record: BookingRecord) -> BookingState | None:
    """The state of a record planning handed back; None when it is no order's booking."""

    if record.reference is None or record.reference.type != REFERENCE_TYPE or record.kind.value == "block":
        return None
    return BookingState(
        booking_id=record.id,
        tenant_id=record.dealership_id,
        order_id=record.reference.id,
        job_id=record.job.id if record.job else None,
        kind=OrderBookingKind(record.kind.value),
        status=OrderBookingStatus(record.status.value),
        starts_at=record.starts_at,
        ends_at=record.ends_at,
        resources=tuple(
            {"resourceId": str(r.resource_id), "kind": r.kind.value, "label": r.label} for r in record.resources
        ),
        replan_cause=record.replan.cause.value if record.replan else None,
        replan_since=record.replan.since if record.replan else None,
        version=record.version,
    )


def _instant(value: str) -> dt.datetime:
    return dt.datetime.fromisoformat(value).astimezone(dt.UTC)


def state_of_fact(message: OutboxMessage) -> BookingState | None:
    """The state a planning booking fact states; None when it is no order's booking."""

    payload = message.payload
    reference = payload.get("reference")
    if not reference or reference.get("type") != REFERENCE_TYPE or payload.get("kind") == "block":
        return None
    replan = payload.get("replan")
    tenant_id = message.tenant_id or uuid.UUID(payload["dealershipId"])
    return BookingState(
        booking_id=uuid.UUID(payload["bookingId"]),
        tenant_id=tenant_id,
        order_id=uuid.UUID(reference["id"]),
        job_id=uuid.UUID(payload["jobId"]) if payload.get("jobId") else None,
        kind=OrderBookingKind(payload["kind"]),
        status=OrderBookingStatus(payload["status"]),
        starts_at=_instant(payload["startsAt"]),
        ends_at=_instant(payload["endsAt"]),
        resources=tuple(
            {"resourceId": r["resourceId"], "kind": r["kind"], "label": r.get("label") or ""}
            for r in payload.get("resources", [])
        ),
        replan_cause=replan["cause"] if replan else None,
        replan_since=_instant(replan["since"]) if replan else None,
        version=int(payload["version"]),
    )


def _row(db: Session, booking_id: uuid.UUID) -> ServiceOrderBooking | None:
    return db.scalar(
        select(ServiceOrderBooking).where(ServiceOrderBooking.booking_id == booking_id).with_for_update()
    )


def apply(db: Session, order: ServiceOrder, state: BookingState) -> bool:
    """Writes `state` into the projection when it is newer than what the row
    shows. The caller holds the order's row lock and commits. Returns whether
    the row changed."""

    if state.order_id != order.id or state.tenant_id != order.tenant_id:
        raise ValueError("a booking state is applied to its own order")
    row = _row(db, state.booking_id)
    if row is not None and row.booking_version >= state.version:
        return False
    if row is None:
        row = ServiceOrderBooking(tenant_id=state.tenant_id, booking_id=state.booking_id, service_order_id=order.id)
        db.add(row)
    row.job_id = state.job_id
    row.kind = state.kind
    row.status = state.status
    row.starts_at = state.starts_at
    row.ends_at = state.ends_at
    row.resources = list(state.resources)
    row.person_count = sum(1 for r in state.resources if r.get("kind") == "person")
    row.replan_cause = state.replan_cause if state.status is OrderBookingStatus.BOOKED else None
    row.replan_since = state.replan_since if state.status is OrderBookingStatus.BOOKED else None
    row.booking_version = state.version
    db.flush()
    return True


def apply_records(db: Session, order: ServiceOrder, records: Iterable[BookingRecord]) -> None:
    """The records an order's own call got back: those of this order are applied
    (a slot's move may mark work of the same order «neu einplanen»)."""

    for record in records:
        state = state_of_record(record)
        if state is not None and state.order_id == order.id:
            apply(db, order, state)


# --- reads ----------------------------------------------------------------------------------


def bookings_of(db: Session, order_id: uuid.UUID, *, include_released: bool = True) -> list[ServiceOrderBooking]:
    stmt = select(ServiceOrderBooking).where(ServiceOrderBooking.service_order_id == order_id)
    if not include_released:
        stmt = stmt.where(ServiceOrderBooking.status == OrderBookingStatus.BOOKED)
    return list(db.scalars(stmt.order_by(ServiceOrderBooking.starts_at, ServiceOrderBooking.id)))


def booked(rows: Sequence[ServiceOrderBooking]) -> list[ServiceOrderBooking]:
    return [row for row in rows if row.status is OrderBookingStatus.BOOKED]


def was_planned(rows: Sequence[ServiceOrderBooking], *, car_came: bool) -> bool:
    """The progress line's «Eingeplant» (KAN-1266), of the order's bookings already read: `is_planned`
    while the car has not come, so it says what the workshop status says; from the arrival on, where
    the status is silent, whether a booking ever planned the order — a walk-in nobody planned was
    not, and work done before its time gives its booking back without unplanning the order."""

    return any(row.kind in PLANNING_KINDS and (car_came or row.status is OrderBookingStatus.BOOKED) for row in rows)


def is_planned(db: Session, order_id: uuid.UUID) -> bool:
    """Whether a live booking plans the order (`PLANNING_KINDS`). The booking is asked, never the
    order's drop-off time: that stays on the order after «Nicht erschienen» or a release."""

    return bool(
        db.scalar(
            select(
                exists().where(
                    ServiceOrderBooking.service_order_id == order_id,
                    ServiceOrderBooking.status == OrderBookingStatus.BOOKED,
                    ServiceOrderBooking.kind.in_(PLANNING_KINDS),
                )
            )
        )
    )
