"""Composition root for Planning's bookings on a vehicle merge (KAN-939; the pattern of
`app/labour_rate_agreement_merge.py`, KAN-831, ADR-232).

A booking carries its car as an opaque id (ADR-221 T5). When vehicle-mdm merges two records,
`vehicle.vehicle_mdm.merged` names the merged one and the one it went into; every booking carrying
the merged record has to carry the record the car lives on. Vehicle sits above Planning, so Planning
never reads it (ADR-131); this module, which may import both `public`s, resolves the live record
through `vehicle.public.resolve_merged_vehicle_id` and hands Planning the move. Delivery is
unordered: X→D delivered after D→T resolves D to T, so a booking never lands on a merged record.

`move_planner_bookings_on_vehicle_merged` is the consumer `planning.bookings_on_vehicle_merged`,
registered by the worker (`app/worker.py`), idempotent by `eventId` (the harness) and by itself (a
redelivery finds nothing left on the merged record).
"""

import logging
import uuid

from sqlalchemy.orm import Session

from app.core.outbox_model import OutboxMessage
from app.planning.public import move_bookings_of_merged_vehicle
from app.vehicle.public import resolve_merged_vehicle_id

logger = logging.getLogger(__name__)

CONSUMER_NAME = "planning.bookings_on_vehicle_merged"


def move_planner_bookings_on_vehicle_merged(db: Session, message: OutboxMessage) -> None:
    payload = message.payload or {}
    duplicate_id = uuid.UUID(payload["vehicleId"])
    live_id = resolve_merged_vehicle_id(db, uuid.UUID(payload["mergedIntoVehicleId"]))
    if live_id == duplicate_id:
        return
    moved = move_bookings_of_merged_vehicle(db, from_vehicle_id=duplicate_id, to_vehicle_id=live_id)
    logger.info("%s: %d booking(s) moved from %s to %s", CONSUMER_NAME, moved, duplicate_id, live_id)
