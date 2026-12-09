"""Composition root for Planning's bookings on a vehicle merge (KAN-939; the pattern of
`app/labour_rate_agreement_merge.py`, KAN-831, ADR-232).

A booking carries its car as an opaque id (ADR-221 T5). When vehicle-mdm merges two records,
`vehicle.vehicle_mdm.merged` names the merged one and the one it went into; every booking carrying
the merged record has to carry the record the car lives on. Vehicle sits above Planning, so Planning
never reads it (ADR-131); this module, which may import both `public`s, resolves the live record
through `vehicle.public.resolve_merged_vehicle_id` and hands Planning the move. Delivery is
unordered: X→D delivered after D→T resolves D to T, so a booking never lands on a merged record.

`move_planner_bookings_on_vehicle_merged` is the consumer `planning.bookings_on_vehicle_merged`,
registered by the worker (`app/consumer_registry.py`), idempotent by `eventId` (the harness) and by itself (a
redelivery finds nothing left on the merged record).

`repair_bookings_left_on_merged_records` is the nightly repair `planning.merged_record_bookings.repair`
(KAN-1036, ADR-047 addendum; registered in `app/daily_job_registry.py` after reconciliation). Aftersales
resolves a merged record when it writes a booking (KAN-972), but a booking resolved just before a merge
commits and written after the consumer ran — or a work follow decided before the merge and carried out
after it — still names the merged record, and nothing would deliver the merge again. The repair asks
Planning for every car its bookings carry, Vehicle which of them are merged, and moves each one's
bookings onto the record it lives on now, one record per transaction.
"""

import dataclasses
import logging
import uuid

from sqlalchemy.orm import Session

from app.core.outbox_model import OutboxMessage
from app.planning.public import move_bookings_of_merged_vehicle, vehicle_ids_on_bookings
from app.vehicle.public import find_merged_vehicle_ids, resolve_merged_vehicle_id

logger = logging.getLogger(__name__)

CONSUMER_NAME = "planning.bookings_on_vehicle_merged"

_MERGED_LOOKUP_BATCH = 1000


def move_planner_bookings_on_vehicle_merged(db: Session, message: OutboxMessage) -> None:
    payload = message.payload or {}
    duplicate_id = uuid.UUID(payload["vehicleId"])
    live_id = resolve_merged_vehicle_id(db, uuid.UUID(payload["mergedIntoVehicleId"]))
    if live_id == duplicate_id:
        return
    moved = move_bookings_of_merged_vehicle(db, from_vehicle_id=duplicate_id, to_vehicle_id=live_id)
    logger.info("%s: %d booking(s) moved from %s to %s", CONSUMER_NAME, moved, duplicate_id, live_id)


@dataclasses.dataclass(frozen=True)
class MergedRecordBookingRepair:
    records: int
    moved: int
    failed: tuple[uuid.UUID, ...]


def repair_bookings_left_on_merged_records(db: Session) -> MergedRecordBookingRepair:
    """KAN-1036: every merged vehicle record a booking still carries gets the consumer's move again,
    onto the record the car lives on now (`resolve_merged_vehicle_id`, the end of the chain). Each
    record commits on its own, so one failing move never rolls back another; a failure is rolled
    back, logged and tried again the next night."""

    # Asked in batches: the cars ever booked only grow, and one IN (...) has a bound-parameter limit.
    carried = sorted(vehicle_ids_on_bookings(db))
    merged = sorted(
        merged_id
        for start in range(0, len(carried), _MERGED_LOOKUP_BATCH)
        for merged_id in find_merged_vehicle_ids(db, carried[start : start + _MERGED_LOOKUP_BATCH])
    )
    db.rollback()  # the reads above end here; each record below is its own transaction
    moved = 0
    failed: list[uuid.UUID] = []
    for duplicate_id in merged:
        try:
            live_id = resolve_merged_vehicle_id(db, duplicate_id)
            moved += move_bookings_of_merged_vehicle(db, from_vehicle_id=duplicate_id, to_vehicle_id=live_id)
            db.commit()
        except Exception:
            db.rollback()
            logger.exception("bookings on merged vehicle record %s could not be moved (KAN-1036)", duplicate_id)
            failed.append(duplicate_id)
    return MergedRecordBookingRepair(records=len(merged), moved=moved, failed=tuple(failed))


def run_daily_merged_record_booking_repair(db: Session) -> None:
    """The daily-job adapter (`planning.merged_record_bookings.repair`). A record whose move failed
    is logged at ERROR and left for the next night; the job itself is done for the day."""

    result = repair_bookings_left_on_merged_records(db)
    if result.failed:
        logger.error(
            "planning.merged_record_bookings.repair: %d of %d merged record(s) could not be repaired",
            len(result.failed), result.records,
        )
    logger.info(
        "planning.merged_record_bookings.repair: %d booking(s) moved off %d merged record(s)",
        result.moved, result.records,
    )
