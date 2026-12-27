"""Odometer + accessory + custody service layer (WP-5 PR-5)."""

import datetime as dt
import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.audit import record_audit_event
from app.vehicle.models.vehicle_history import (
    OdometerSource,
    VehicleAccessory,
    VehicleOdometerReading,
)
from app.vehicle.services.group_vehicle import note_betrieb_knows
from app.vehicle.services.list_values import refresh_list_rows


def record_odometer_reading(
    db: Session,
    *,
    vehicle_id: uuid.UUID,
    value: int,
    reading_date: dt.date,
    source: OdometerSource,
    recording_tenant_id: uuid.UUID,
    commit: bool = True,
    plausible_as_of_reading_date: bool = False,
) -> VehicleOdometerReading:
    """A lower reading is accepted and flagged, never rejected (amended
    FR-V-07) — implausible is decided once, here, against whatever the
    current mileage was AT THIS MOMENT, and stored permanently on the row.
    It is not recomputed later, so an out-of-order backfill import can't
    silently flip the flag on a reading nobody re-reads. The one exception
    is «VIN korrigieren» (KAN-935, `service_stay_readings._move`), audited.

    `commit=False` flushes only: a consumer's harness commits the reading
    with its processed-event row (KAN-813).

    `plausible_as_of_reading_date` (KAN-1089): a reading recorded late for
    a day in the past is judged against the reading the car had on that
    day — the latest dated on or before it — not against one taken since,
    which a genuine older reading is naturally lower than.
    """

    current = current_mileage(
        db, vehicle_id=vehicle_id, on_or_before=reading_date if plausible_as_of_reading_date else None
    )
    implausible = current is not None and value < current.value

    reading = VehicleOdometerReading(
        vehicle_id=vehicle_id,
        value=value,
        reading_date=reading_date,
        source=source,
        implausible=implausible,
        recording_tenant_id=recording_tenant_id,
    )
    db.add(reading)
    note_betrieb_knows(db, tenant_id=recording_tenant_id, vehicle_id=vehicle_id)  # KAN-1339
    refresh_list_rows(db, [vehicle_id])  # KAN-1112: the mileage, for every group that knows the car
    if not commit:
        return reading
    db.commit()
    db.refresh(reading)
    return reading


def current_mileage(
    db: Session, *, vehicle_id: uuid.UUID, on_or_before: dt.date | None = None
) -> VehicleOdometerReading | None:
    """Most recent reading BY READING DATE, not insert date — an implausible
    (lower) reading never displaces a genuinely later, higher one just
    because it was entered afterwards; ties broken by insert order via id.
    `on_or_before` asks what was current on that day (KAN-1089).
    """

    stmt = select(VehicleOdometerReading).where(VehicleOdometerReading.vehicle_id == vehicle_id)
    if on_or_before is not None:
        stmt = stmt.where(VehicleOdometerReading.reading_date <= on_or_before)
    return db.scalar(
        stmt.order_by(VehicleOdometerReading.reading_date.desc(), VehicleOdometerReading.id.desc()).limit(1)
    )


def list_odometer_readings(db: Session, *, vehicle_id: uuid.UUID) -> list[VehicleOdometerReading]:
    """Every reading, implausible ones included and clearly flagged — never
    excluded, never behind a toggle (amended FR-V-07's explicit rule).
    """

    return list(
        db.scalars(
            select(VehicleOdometerReading)
            .where(VehicleOdometerReading.vehicle_id == vehicle_id)
            .order_by(VehicleOdometerReading.reading_date.desc())
        ).all()
    )


def add_accessory(
    db: Session,
    *,
    vehicle_id: uuid.UUID,
    accessory_type: str,
    description: str | None,
    valid_from: dt.date,
    recording_tenant_id: uuid.UUID,
) -> VehicleAccessory:
    accessory = VehicleAccessory(
        vehicle_id=vehicle_id,
        accessory_type=accessory_type,
        description=description,
        valid_from=valid_from,
        valid_to=None,
        recording_tenant_id=recording_tenant_id,
    )
    db.add(accessory)
    note_betrieb_knows(db, tenant_id=recording_tenant_id, vehicle_id=vehicle_id)  # KAN-1339
    db.commit()
    db.refresh(accessory)
    return accessory


ACCESSORY_ENTITY_TYPE = "vehicle_accessory"
ACTION_ACCESSORY_ENDED = "accessory_ended"


def _accessory_audit(accessory: VehicleAccessory) -> dict[str, object]:
    return {
        "vehicleId": str(accessory.vehicle_id),
        "accessoryType": accessory.accessory_type,
        "description": accessory.description,
        "validFrom": accessory.valid_from.isoformat(),
        "validTo": accessory.valid_to.isoformat() if accessory.valid_to else None,
        "recordingTenantId": str(accessory.recording_tenant_id),
    }


def remove_accessory(
    db: Session,
    *,
    accessory: VehicleAccessory,
    valid_to: dt.date,
    actor_id: uuid.UUID | None,
    tenant_id: uuid.UUID,
) -> VehicleAccessory:
    """Sets valid_to; the row is never deleted (FR-V-13).

    KAN-427 (Anto, 2026-11-03, option B): the car is shared, so any Betrieb
    with vehicle_mdm write may end an accessory another Betrieb recorded —
    and every end is audited with the actor, the ending Betrieb and the row
    as it was (its recording Betrieb included), so an end by someone else is
    never untraceable. Both Betriebe see it (Anto, 2026-11-04, option A): the
    row is written under the ending Betrieb (`tenant_id`) and, when another
    Betrieb recorded the accessory, once more under that one. An accessory
    already ended is left as it is: a repeated DELETE neither moves its end
    date nor writes another audit row.
    """

    if accessory.valid_to is not None:
        return accessory
    before = _accessory_audit(accessory)
    accessory.valid_to = valid_to
    after = _accessory_audit(accessory)
    for audit_tenant_id in dict.fromkeys((tenant_id, accessory.recording_tenant_id)):
        record_audit_event(
            db,
            entity_type=ACCESSORY_ENTITY_TYPE,
            entity_id=accessory.id,
            tenant_id=audit_tenant_id,
            action=ACTION_ACCESSORY_ENDED,
            actor_id=actor_id,
            before=before,
            after=after,
        )
    db.commit()
    db.refresh(accessory)
    return accessory

