"""A due date follows its car's merge (KAN-1529, AS11-01; ADR-516).

`vehicle.vehicle_mdm.merged` → `aftersales.vehicle_merged` moves every due date naming the merged
record onto the record the car lives on now, with that record's name, whatever its state — as the
car's orders and stays move (KAN-837, KAN-813). Two records were one car, so «one open due date per
kind» (3.1) holds after the merge too: where both records had an open due date of one kind at one
Betrieb, the survivor's stays open and the duplicate's is closed «verworfen» with the reason
`record_merged` — the system's, audited, its date and mileage kept in its history. Declined work
is one per declined job and never collides.

Called by the consumer under the duplicate's merge lock (`lock_order_vehicle`), after the orders
moved; it takes the survivor's due-date lock per Betrieb, as a hand-made due date does. Flushes
only: the consumer's harness commits with the processed-event row. A redelivery finds nothing left
to move.
"""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.aftersales.models.due_date import (
    VEHICLE_LABEL_LENGTH,
    DueDateDismissal,
    DueDateState,
    DueKind,
    ServiceDueDate,
)
from app.aftersales.services.car_names import name_of_recorded_car
from app.aftersales.services.service_order import advisory_lock
from app.core.audit import record_audit_event
from app.core.base import utcnow
from app.vehicle.public import resolve_merged_vehicle_id

ENTITY_TYPE = "service_due_date"


def _slot(due: ServiceDueDate) -> tuple[uuid.UUID, DueKind, uuid.UUID | None] | None:
    """What «one open per kind» counts an open due date under; declined work counts per job."""

    if due.state is not DueDateState.OPEN or due.kind is DueKind.DECLINED_WORK:
        return None
    return due.tenant_id, due.kind, due.own_kind_id


def _snapshot(due: ServiceDueDate) -> dict:
    return {
        "vehicleId": str(due.vehicle_id),
        "vehicleLabel": due.vehicle_label,
        "state": due.state.value,
        "dismissalReason": due.dismissal_reason.value if due.dismissal_reason else None,
    }


def repoint_due_dates_on_vehicle_merge(
    db: Session, *, duplicate_vehicle_id: uuid.UUID, survivor_vehicle_id: uuid.UUID
) -> list[uuid.UUID]:
    """Moves the duplicate's due dates onto the live record; returns the ids moved."""

    live_id = resolve_merged_vehicle_id(db, survivor_vehicle_id)
    if live_id == duplicate_vehicle_id:
        return []
    moving = list(
        db.scalars(
            select(ServiceDueDate)
            .where(ServiceDueDate.vehicle_id == duplicate_vehicle_id)
            .order_by(ServiceDueDate.id)
            .with_for_update()
        )
    )
    if not moving:
        return []
    for tenant_id in sorted({due.tenant_id for due in moving}):
        advisory_lock(db, f"aftersales.due_dates:{tenant_id}:{live_id}")
    taken = {
        slot
        for due in db.scalars(
            select(ServiceDueDate).where(
                ServiceDueDate.vehicle_id == live_id, ServiceDueDate.state == DueDateState.OPEN
            )
        )
        if (slot := _slot(due)) is not None
    }
    names = {
        tenant_id: name_of_recorded_car(db, tenant_id=tenant_id, vehicle_id=live_id)
        for tenant_id in {due.tenant_id for due in moving}
    }
    now = utcnow()
    for due in moving:
        before = _snapshot(due)
        slot = _slot(due)
        if slot is not None and slot in taken:
            due.state = DueDateState.DISMISSED
            due.dismissal_reason = DueDateDismissal.RECORD_MERGED
            due.closed_at = now
            due.closed_by = None
        elif slot is not None:
            taken.add(slot)
        due.vehicle_id = live_id
        name = names[due.tenant_id]
        if name is not None:
            due.vehicle_label, due.vehicle_label_refreshed_at = name.label[:VEHICLE_LABEL_LENGTH], now
        due.version += 1
        due.updated_by = None
        db.flush()
        record_audit_event(
            db, entity_type=ENTITY_TYPE, entity_id=due.id, tenant_id=due.tenant_id,
            action="service_due_date_vehicle_merged", actor_id=None, before=before, after=_snapshot(due),
            reason=f"vehicle {duplicate_vehicle_id} merged into {live_id}",
        )
    return [due.id for due in moving]
