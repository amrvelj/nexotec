"""Aftersales' consumers (KAN-837), registered in `app/consumer_registry.py` (KAN-1083).

- `contact.merged` → `aftersales.contact_merged`: the orders naming the
  duplicate as customer, invoice recipient or driver move to the survivor.
- `vehicle.vehicle_mdm.merged` → `aftersales.vehicle_merged`: the orders
  naming the merged record move to the record the car lives on now, and
  (KAN-1529) so do its due dates (`services/due_date_merge.py`).

- `vehicle.vehicle_plate.recorded` / `.ended` → `aftersales.car_names_on_plate_*`
  (KAN-942): the orders and stays naming the car take the name its plate
  now gives it; the nightly `aftersales.order_labels` stays the backstop.

All in Aftersales' own transaction (ADR-047), idempotent by eventId through
the consumer harness, and a redelivery finds nothing left to move
(`services/order_references.py`).

KAN-812 (criterion 6) — planning's booking facts → Aftersales' projection of
an order's bookings (`services/planner_follow.py`): one consumer per fact,
one handler. A fact of a booking that is no order's is a no-op; a fact applies
only when its version is newer than the row's, so a redelivery or a late
fact changes nothing. The order's slot moved on the planner page moves the
order's time (decision 12).
"""

import logging
import uuid

from sqlalchemy.orm import Session

from app.aftersales.services import due_date_merge, order_references, planner_follow
from app.core.outbox_model import OutboxMessage
from app.planning.public import (
    BOOKING_BOOKED_EVENT,
    BOOKING_MARKED_FOR_REPLANNING_EVENT,
    BOOKING_MOVED_EVENT,
    BOOKING_RELEASED_EVENT,
)
from app.vehicle.public import PLATE_ENDED_EVENT, PLATE_RECORDED_EVENT

logger = logging.getLogger(__name__)

CONTACT_MERGED_CONSUMER = "aftersales.contact_merged"
VEHICLE_MERGED_CONSUMER = "aftersales.vehicle_merged"
# KAN-942: the register's fact → the consumer that renames the car on its orders and stays.
PLATE_CONSUMERS = {
    PLATE_RECORDED_EVENT: "aftersales.car_names_on_plate_recorded",
    PLATE_ENDED_EVENT: "aftersales.car_names_on_plate_ended",
}
# KAN-812: planning's fact → the consumer that projects it onto the order.
BOOKING_PROJECTION_CONSUMERS = {
    BOOKING_BOOKED_EVENT: "aftersales.order_bookings_on_booked",
    BOOKING_MOVED_EVENT: "aftersales.order_bookings_on_moved",
    BOOKING_RELEASED_EVENT: "aftersales.order_bookings_on_released",
    BOOKING_MARKED_FOR_REPLANNING_EVENT: "aftersales.order_bookings_on_marked_for_replanning",
}


def handle_contact_merged_message(db: Session, message: OutboxMessage) -> None:
    moved = order_references.handle_contact_merged(db, message)
    logger.info("%s: %d workshop order(s) moved", CONTACT_MERGED_CONSUMER, len(moved))


def handle_vehicle_merged_message(db: Session, message: OutboxMessage) -> None:
    moved = order_references.handle_vehicle_merged(db, message)
    # KAN-1529: the car's due dates follow under the same merge lock, the orders taken first.
    due_dates = due_date_merge.repoint_due_dates_on_vehicle_merge(
        db, duplicate_vehicle_id=message.aggregate_id,
        survivor_vehicle_id=uuid.UUID((message.payload or {})["mergedIntoVehicleId"]),
    )
    logger.info(
        "%s: %d workshop order(s), %d due date(s) moved", VEHICLE_MERGED_CONSUMER, len(moved), len(due_dates)
    )


def handle_plate_fact_message(db: Session, message: OutboxMessage) -> None:
    renamed = order_references.rename_cars_on_plate_fact(db, message)
    logger.info("%s: %d workshop row(s) renamed", message.event_type, renamed)


def handle_booking_fact_message(db: Session, message: OutboxMessage) -> None:
    changed = planner_follow.handle_fact(db, message)
    logger.info("%s: booking %s %s", message.event_type, message.aggregate_id, "applied" if changed else "unchanged")
