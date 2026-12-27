"""The mileages of a workshop stay on the car's record (KAN-813, KAN-817, KAN-862, KAN-935).

Aftersales states three facts about a stay — it began, it ended, its car was identified — each
with the stay's one payload (ADR-202). A stay's arrival and its departure each become one
«service visit» reading, on the record the newest of these facts names.

**In any order, any number of times** (rule 6: delivery is at least once, and a retried message
comes later than its successor). The reading keeps the stay it comes from, which of its two
mileages it is, and when the fact that placed it occurred: an older fact that arrives late
changes nothing, and a newer one that names another car moves the reading there.

**«VIN korrigieren»** (KAN-935, ruling 234) is such a newer fact: `correctedFromVehicleId` names
the record the VIN was typed for wrongly. The reading leaves it, is judged against the corrected
car's own history on its day (FR-V-07), and the move is audited. What was flagged implausible on
the wrong car only because of it loses that flag (`_clear_flags_it_caused`). A reading recorded
before the stay's id was kept is found once on the wrong car by Betrieb, source, day and value.
"""

from __future__ import annotations

import datetime as dt
import uuid
from collections.abc import Collection

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.audit import record_audit_event
from app.core.outbox_model import OutboxMessage
from app.vehicle.models.vehicle_history import OdometerSource, ServiceStayMoment, VehicleOdometerReading
from app.vehicle.services.list_values import lock_cars, refresh_list_rows
from app.vehicle.services.merge import resolve_merged_id
from app.vehicle.services.vehicle_history import current_mileage, record_odometer_reading

READING_ENTITY_TYPE = "vehicle_odometer_reading"
ACTION_MOVED = "moved_on_vin_correction"
ACTION_FLAG_CLEARED = "flag_cleared_on_vin_correction"

_PAYLOAD_KEYS = {
    ServiceStayMoment.ARRIVAL: ("arrivalMileage", "arrivedOn"),
    ServiceStayMoment.DEPARTURE: ("departureMileage", "departedOn"),
}


def apply_stay_message(db: Session, message: OutboxMessage, *, moments: Collection[ServiceStayMoment]) -> None:
    """The mileages of `moments` the stay's fact carries, on the record it names. A mileage nobody
    read is left out, and so is everything about a car before its VIN: its mileages come with
    `…vehicle_identified`. Flushes only; the harness commits with the processed-event row."""

    if message.tenant_id is None:
        raise ValueError(f"{message.event_type} message {message.id} has no tenant_id.")
    payload = message.payload or {}
    if not payload.get("vehicleId"):
        return
    corrected_from = payload.get("correctedFromVehicleId")
    for moment in moments:
        value, day = (payload.get(key) for key in _PAYLOAD_KEYS[moment])
        if value is None or not day:
            continue
        _apply(
            db,
            stay_id=message.aggregate_id,
            moment=moment,
            stated_at=message.occurred_at,
            vehicle_id=resolve_merged_id(db, uuid.UUID(payload["vehicleId"])),
            value=int(value),
            reading_date=dt.date.fromisoformat(day),
            tenant_id=message.tenant_id,
            corrected_from=uuid.UUID(corrected_from) if corrected_from else None,
        )


def _apply(
    db: Session,
    *,
    stay_id: uuid.UUID,
    moment: ServiceStayMoment,
    stated_at: dt.datetime,
    vehicle_id: uuid.UUID,
    value: int,
    reading_date: dt.date,
    tenant_id: uuid.UUID,
    corrected_from: uuid.UUID | None,
) -> None:
    # KAN-1112: the cars before their readings, as a merge takes the two.
    lock_cars(db, {vehicle_id} if corrected_from is None else {vehicle_id, resolve_merged_id(db, corrected_from)})
    reading = db.scalar(
        select(VehicleOdometerReading)
        .where(VehicleOdometerReading.service_stay_id == stay_id, VehicleOdometerReading.service_stay_moment == moment)
        .with_for_update()
    )
    if reading is None and corrected_from is not None:
        reading = _recorded_before_the_stay_was_kept(
            db, on={corrected_from, resolve_merged_id(db, corrected_from)}, value=value, reading_date=reading_date,
            tenant_id=tenant_id,
        )
    if reading is None:
        reading = record_odometer_reading(
            db,
            vehicle_id=vehicle_id,
            value=value,
            reading_date=reading_date,
            source=OdometerSource.SERVICE_VISIT,
            recording_tenant_id=tenant_id,
            commit=False,
        )
    elif reading.service_stay_stated_at is not None and stated_at <= reading.service_stay_stated_at:
        return  # an older fact, delivered late: the reading already is where a newer one put it
    elif reading.vehicle_id != vehicle_id:
        _move(db, reading, vehicle_id=vehicle_id)
    reading.service_stay_id = stay_id
    reading.service_stay_moment = moment
    reading.service_stay_stated_at = stated_at
    db.flush()


def _recorded_before_the_stay_was_kept(
    db: Session, *, on: set[uuid.UUID], value: int, reading_date: dt.date, tenant_id: uuid.UUID
) -> VehicleOdometerReading | None:
    return db.scalar(
        select(VehicleOdometerReading)
        .where(
            VehicleOdometerReading.vehicle_id.in_(on),
            VehicleOdometerReading.recording_tenant_id == tenant_id,
            VehicleOdometerReading.source == OdometerSource.SERVICE_VISIT,
            VehicleOdometerReading.reading_date == reading_date,
            VehicleOdometerReading.value == value,
            VehicleOdometerReading.service_stay_id.is_(None),
        )
        .order_by(VehicleOdometerReading.id)
        .limit(1)
        .with_for_update()
    )


def _move(db: Session, reading: VehicleOdometerReading, *, vehicle_id: uuid.UUID) -> None:
    left_vehicle_id = reading.vehicle_id
    before = {"vehicleId": str(left_vehicle_id), "implausible": reading.implausible}
    current = current_mileage(db, vehicle_id=vehicle_id, on_or_before=reading.reading_date)
    reading.vehicle_id = vehicle_id
    reading.implausible = current is not None and reading.value < current.value
    refresh_list_rows(db, [left_vehicle_id, vehicle_id])  # KAN-1112
    record_audit_event(
        db,
        entity_type=READING_ENTITY_TYPE,
        entity_id=reading.id,
        tenant_id=reading.recording_tenant_id,
        action=ACTION_MOVED,
        actor_id=None,
        before=before,
        after={
            "vehicleId": str(vehicle_id),
            "implausible": reading.implausible,
            "value": reading.value,
            "readingDate": reading.reading_date.isoformat(),
        },
    )
    _clear_flags_it_caused(db, reading, on=left_vehicle_id)


def _clear_flags_it_caused(db: Session, moved: VehicleOdometerReading, *, on: uuid.UUID) -> None:
    """The readings of the car `moved` left, recorded after it for its day or later and flagged
    implausible, are judged once more without it. A flag is only ever cleared here, never set
    (FR-V-07). One recorded after `moved` for an earlier day keeps its flag: nothing tells whether it
    was judged against the latest reading or against its own day's."""

    flagged = db.scalars(
        select(VehicleOdometerReading)
        .where(
            VehicleOdometerReading.vehicle_id == on,
            VehicleOdometerReading.implausible.is_(True),
            VehicleOdometerReading.id > moved.id,
            VehicleOdometerReading.reading_date >= moved.reading_date,
        )
        .order_by(VehicleOdometerReading.id)
        .with_for_update()
    ).all()
    for reading in flagged:
        if _below_what_is_left(db, reading):
            continue
        reading.implausible = False
        db.flush()
        record_audit_event(
            db,
            entity_type=READING_ENTITY_TYPE,
            entity_id=reading.id,
            tenant_id=reading.recording_tenant_id,
            action=ACTION_FLAG_CLEARED,
            actor_id=None,
            before={"implausible": True},
            after={"implausible": False, "movedReadingId": str(moved.id)},
        )


def _below_what_is_left(db: Session, reading: VehicleOdometerReading) -> bool:
    """Judged as it was then, against the latest reading (`current_mileage`'s order) recorded before it
    (ids are UUIDv7), or as a moved and a backfilled one are, against the latest up to its own day."""

    latest = (
        select(VehicleOdometerReading.value)
        .where(VehicleOdometerReading.vehicle_id == reading.vehicle_id, VehicleOdometerReading.id != reading.id)
        .order_by(VehicleOdometerReading.reading_date.desc(), VehicleOdometerReading.id.desc())
        .limit(1)
    )
    judged_against = (
        db.scalar(latest.where(VehicleOdometerReading.id < reading.id)),
        db.scalar(latest.where(VehicleOdometerReading.reading_date <= reading.reading_date)),
    )
    return any(value is not None and reading.value < value for value in judged_against)
