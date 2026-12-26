"""Planning's booking facts, as Aftersales applies them (KAN-812, criterion 6;
the consumers in `consumers.py`).

Planning never calls Aftersales (ADR-211): what changes in the planner
reaches the order through planning's facts. Each fact of a booking whose
reference is an order is written into the projection (`order_bookings.apply`,
a newer version wins) and the workshop status worked out again (KAN-950:
`workshop_status.apply_bookings`), and **drop-off and pick-up stay one fact** (decision
12): when the order's own slot was moved on the planner page, the order's
time follows in the same step it reaches Aftersales (history row
`service_order_slot_followed`, no actor), and a no-show ends
with that new date (decision 323). A slot released on the planner page keeps
the order's time; the order shows «kein Slot reserviert» until a new time is
set. A frozen order (ready for billing, cancelled) does not follow. A move that would put the
pick-up before the drop-off is not followed:
the order keeps its times and the nightly reconciliation reports the
difference.

Lock order: the order's row first, then the projection row — as every write
path of the order takes them.
"""

from __future__ import annotations

import logging

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.aftersales.models.order_planning import NoShowEnd, OrderBookingKind, OrderBookingStatus
from app.aftersales.models.service_order import ServiceOrder
from app.aftersales.services import no_shows, order_bookings, workshop_status
from app.aftersales.services.order_bookings import BookingState
from app.aftersales.services.service_order import OPEN_STATES, record_order_change
from app.core.outbox_model import OutboxMessage

logger = logging.getLogger(__name__)


def _follow_slot(db: Session, order: ServiceOrder, state: BookingState) -> None:
    # Only an open order's time follows, as only an open order's time is set at the desk
    # (`appointment.set_time` refuses a frozen order); whether a ready-for-billing order's pick-up
    # may still move is open with Anto (KAN-812).
    if state.status is not OrderBookingStatus.BOOKED or order.state not in OPEN_STATES:
        return
    if state.kind is OrderBookingKind.DROP_OFF and order.drop_off_booking_id == state.booking_id:
        before = order.drop_off_at
        if before == state.starts_at:
            return
        if order.pick_up_at is not None and state.starts_at >= order.pick_up_at:
            logger.warning(
                "aftersales_drop_off_not_followed",
                extra={"serviceOrderId": str(order.id), "bookingId": str(state.booking_id)},
            )
            return
        order.drop_off_at = state.starts_at
        no_shows.end_open(db, order, reason=NoShowEnd.NEW_DATE, actor_id=None)
    elif state.kind is OrderBookingKind.PICK_UP and order.pick_up_booking_id == state.booking_id:
        before = order.pick_up_at
        if before == state.starts_at:
            return
        if order.drop_off_at is not None and state.starts_at <= order.drop_off_at:
            logger.warning(
                "aftersales_pick_up_not_followed",
                extra={"serviceOrderId": str(order.id), "bookingId": str(state.booking_id)},
            )
            return
        order.pick_up_at = state.starts_at
    else:
        return
    record_order_change(
        db,
        order,
        action="service_order_slot_followed",
        actor_id=None,
        before={"kind": state.kind.value, "at": before.isoformat() if before else None},
        after={"kind": state.kind.value, "at": state.starts_at.isoformat(), "bookingId": str(state.booking_id)},
    )


def handle_fact(db: Session, message: OutboxMessage) -> bool:
    """A planning booking fact, in Aftersales' own transaction (the harness
    commits). A booking of no order, or of an order this Betrieb does not hold,
    is left alone. Returns whether the projection changed."""

    state = order_bookings.state_of_fact(message)
    if state is None:
        return False
    order = db.scalar(
        select(ServiceOrder)
        .where(ServiceOrder.id == state.order_id, ServiceOrder.tenant_id == state.tenant_id)
        .with_for_update()
    )
    if order is None:
        logger.info(
            "aftersales_booking_fact_without_order",
            extra={"bookingId": str(state.booking_id), "eventId": str(message.id)},
        )
        return False
    if not workshop_status.apply_bookings(db, order, [state]):
        return False
    _follow_slot(db, order, state)
    return True
