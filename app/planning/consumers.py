"""The planning context's outbox consumers, registered in
`app/consumer_registry.py` (KAN-1083):

- `platform.module_entitlement.granted` ->
  `planning.starting_sets_on_module_granted`
  (`handle_module_entitlement_granted_message`, KAN-808 PR-1d; ADR-222): when a
  Betrieb holds Aftersales, Nexotec's technician and workplace types are
  copied into its planner lists, once ever (`services/starting_sets.py`). A
  grant of any other module is a no-op. Idempotent twice over: by `eventId`
  (the harness, `consume_once`, which commits) and by the Betrieb's marker row,
  so a re-grant or a restated fact with a new `eventId` copies nothing either.

- `platform.dealership.updated` ->
  `planning.sample_names_on_dealership_updated`
  (`handle_dealership_updated_message`, KAN-841): when the Betrieb's
  correspondence language is among the changed fields, its planner entries
  that are still samples take that language's name (`rename_samples`). Any
  other change is a no-op. Idempotent by `eventId` and by itself: the language
  is re-read through `platform.public`, and a sample already in it is left
  alone, so a redelivery or an older fact arriving late renames nothing wrong.

- the workshop's `aftersales.service_order.vehicle_identified` (the event name handed in by the
  composition root, `app/consumer_registry.py`; planning names no context above it) ->
  `planning.order_bookings_on_vehicle_identified` (`handle_order_vehicle_identified_message`,
  KAN-862, ADR-242 T3): the order's bookings that carry the car the order left (`fromCarId`,
  KAN-939; a corrected VIN's `formerCarIds`, KAN-935) move to the car's record, with its label
  (`services/bookings.py::move_order_bookings_to_vehicle`). Idempotent by `eventId` and by itself:
  a booking already on the record is not touched. A fact older than a correction of the same order
  moves nothing (`_corrected_since`).

- worktime's `worktime.pattern.changed` -> `planning.person_hours_on_pattern_changed`
  (`handle_pattern_changed_message`, KAN-1872, ADR-522 (4)): the person's whole working patterns
  replace planning's copy of them (`services/person_hours.py`), unless a newer version is held.
  Idempotent by `eventId` and by the version, so facts out of order end in the newest state. A
  booking already made is not judged again.

- worktime's `worktime.break.changed` -> `planning.breaks_on_break_changed` (`handle_break_changed_message`,
  KAN-1874, ADR-522 (4)): the planner's copy of the Betrieb's fixed breaks (`services/fixed_breaks.py`), a
  removed one kept as removed; and `worktime.absence.requested`, `.approved`, `.changed`, `.cancelled` ->
  `planning.absences_on_absence_{requested,approved,changed,cancelled}` (`handle_absence_message`): its copy of
  the people's absences (`services/person_absences.py`), a refused or withdrawn one kept. An approved absence
  marks the person's bookings it newly takes time of «neu einplanen» in the same transaction
  (`booking_marks.mark_bookings_of_absence`). Idempotent by `eventId` and by the owner's version, as above.

The module grant is acted on as stated, without re-reading the entitlement: a Betrieb
that held Aftersales for a moment got its starting sets, which stay inert
without the module (delivery is unordered; the sets are copied once whatever
arrives later).
"""

import uuid

from sqlalchemy import literal, select, tuple_
from sqlalchemy.orm import Session

from app.core.outbox_model import OutboxMessage
from app.core.permissions import ModuleCode
from app.planning.services.booking_marks import mark_bookings_of_absence
from app.planning.services.bookings import move_order_bookings_to_vehicle
from app.planning.services.fixed_breaks import apply_break
from app.planning.services.locks import lock_bookings
from app.planning.services.person_absences import apply_absence
from app.planning.services.person_hours import apply_person_hours
from app.planning.services.starting_sets import copy_starting_sets, rename_samples
from app.platform.public import DEALERSHIP_UPDATED_EVENT, MODULE_ENTITLEMENT_GRANTED_EVENT
from app.worktime.public import (
    ABSENCE_APPROVED_EVENT,
    ABSENCE_CANCELLED_EVENT,
    ABSENCE_CHANGED_EVENT,
    ABSENCE_REQUESTED_EVENT,
    BREAK_CHANGED_EVENT,
    PATTERN_CHANGED_EVENT,
)

STARTING_SETS_CONSUMER_NAME = "planning.starting_sets_on_module_granted"
STARTING_SETS_EVENT_TYPE = MODULE_ENTITLEMENT_GRANTED_EVENT
SAMPLE_NAMES_CONSUMER_NAME = "planning.sample_names_on_dealership_updated"
SAMPLE_NAMES_EVENT_TYPE = DEALERSHIP_UPDATED_EVENT
_LANGUAGE_FIELD = "defaultCorrespondenceLanguage"
ORDER_VEHICLE_IDENTIFIED_CONSUMER_NAME = "planning.order_bookings_on_vehicle_identified"
PERSON_HOURS_CONSUMER_NAME = "planning.person_hours_on_pattern_changed"
PERSON_HOURS_EVENT_TYPE = PATTERN_CHANGED_EVENT
BREAKS_CONSUMER_NAME = "planning.breaks_on_break_changed"
BREAKS_EVENT_TYPE = BREAK_CHANGED_EVENT
# Each fact of an absence with its consumer's name; one handler for all of them.
ABSENCE_CONSUMERS = (
    (ABSENCE_REQUESTED_EVENT, "planning.absences_on_absence_requested"),
    (ABSENCE_APPROVED_EVENT, "planning.absences_on_absence_approved"),
    (ABSENCE_CHANGED_EVENT, "planning.absences_on_absence_changed"),
    (ABSENCE_CANCELLED_EVENT, "planning.absences_on_absence_cancelled"),
)


def handle_module_entitlement_granted_message(db: Session, message: OutboxMessage) -> None:
    if message.payload.get("module") != ModuleCode.AFTERSALES.value:
        return
    if message.tenant_id is None:
        raise ValueError(f"{message.event_type} message {message.id} has no tenant_id.")
    copy_starting_sets(db, dealership_id=message.tenant_id, source_event_id=message.id)


def handle_dealership_updated_message(db: Session, message: OutboxMessage) -> None:
    if _LANGUAGE_FIELD not in (message.payload.get("changedFields") or []):
        return
    if message.tenant_id is None:
        raise ValueError(f"{message.event_type} message {message.id} has no tenant_id.")
    rename_samples(db, dealership_id=message.tenant_id, source_event_id=message.id)


def _corrected_since(db: Session, message: OutboxMessage) -> bool:
    """KAN-935: a newer fact about this order names its `formerCarIds`. It moves the bookings of every
    car the order named, so this one, delivered late, has nothing left to say — and would undo it where
    the VIN was corrected there and back (A to B to A): it still says «from A to B»."""

    newer = select(OutboxMessage.id).where(
        OutboxMessage.aggregate_id == message.aggregate_id,
        OutboxMessage.event_type == message.event_type,
        OutboxMessage.tenant_id == message.tenant_id,
        OutboxMessage.payload["formerCarIds"].as_string().is_not(None),
        tuple_(OutboxMessage.occurred_at, OutboxMessage.id)
        > tuple_(literal(message.occurred_at, OutboxMessage.occurred_at.type), literal(message.id, OutboxMessage.id.type)),
    )
    return db.scalar(newer.limit(1)) is not None


def handle_order_vehicle_identified_message(db: Session, message: OutboxMessage) -> None:
    payload = message.payload or {}
    if message.tenant_id is None:
        raise ValueError(f"{message.event_type} message {message.id} has no tenant_id.")
    if not payload.get("vehicleId"):
        raise ValueError(f"{message.event_type} message {message.id} names no vehicleId.")
    lock_bookings(db, message.tenant_id)  # before the question: the newer fact may be moving them right now
    if _corrected_since(db, message):
        return
    # KAN-939: the car the order left; KAN-935, a corrected VIN: every car it named before, so the
    # bookings follow also when the fact that put them on the wrong car comes after this one. Both are
    # absent on a fact published before KAN-939.
    left = payload.get("formerCarIds") or ([payload["fromCarId"]] if payload.get("fromCarId") else None)
    move_order_bookings_to_vehicle(
        db,
        dealership_id=message.tenant_id,
        reference_id=message.aggregate_id,
        to_vehicle_id=uuid.UUID(payload["vehicleId"]),
        vehicle_label=payload.get("vehicleLabel"),
        from_vehicle_ids=[uuid.UUID(car_id) for car_id in left] if left else None,
    )


def handle_pattern_changed_message(db: Session, message: OutboxMessage) -> None:
    if message.tenant_id is None:
        raise ValueError(f"{message.event_type} message {message.id} has no tenant_id.")
    apply_person_hours(
        db,
        dealership_id=message.tenant_id,
        user_id=uuid.UUID(message.payload["userId"]),
        version=message.payload["version"],
        patterns=message.payload["patterns"],
    )


def handle_break_changed_message(db: Session, message: OutboxMessage) -> None:
    if message.tenant_id is None:
        raise ValueError(f"{message.event_type} message {message.id} has no tenant_id.")
    apply_break(db, dealership_id=message.tenant_id, payload=message.payload)


def handle_absence_message(db: Session, message: OutboxMessage) -> None:
    if message.tenant_id is None:
        raise ValueError(f"{message.event_type} message {message.id} has no tenant_id.")
    before, after = apply_absence(db, dealership_id=message.tenant_id, payload=message.payload)
    if after is not None:
        mark_bookings_of_absence(db, dealership_id=message.tenant_id, before=before, after=after)
