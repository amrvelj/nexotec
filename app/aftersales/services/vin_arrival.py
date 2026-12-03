"""The VIN arrives (KAN-862; ADR-242 (4), criterion 3 and 4; rulings 36, 185).

An order for a car before its VIN names the configuration in mode `record` that «find the car»
made. When the VIN is entered — on the order's overview or with «Fahrzeug ist da» — it is one
Aftersales service function, `enter_vin`, in two halves (ADR-047, rule 12):

1. **Vehicle's half**, on Vehicle's own sessions: `vehicle.public.assign_vin_to_record_configuration`
   normalises the VIN, finds or creates the car's record (`resolve_vehicle_mdm_by_vin`) and links
   the configuration to it. It is idempotent: a retry writes nothing and answers the same record,
   so no compensation is needed — a second half that failed is simply run again.
2. **Aftersales' half**, one transaction: every order and stay of this Betrieb naming that
   configuration and no record yet takes the record (`vehicle_id`; the configuration id stays, the
   car's history). A running stay of the configuration meets a running stay the record already has
   here (the same car, received through another order): the two become one, as a vehicle merge
   makes them (KAN-860's rule; check 23) — its orders join the stay that stays.

Locks, in ADR-237's order: the configuration's lock and the record's merge lock, then both stay
locks, then the orders in id order, read afresh. The order's If-Match is judged after them.

Facts, in the same transaction (the outbox):
- `aftersales.service_order.vehicle_identified`, one per order (the order's payload shape, its
  `vehicleId` now set beside its `configurationId`): Planning moves the order's bookings from the
  configuration to the record (ADR-242 T3).
- `aftersales.service_stay.vehicle_identified`, one per stay (the stay's payload shape): Vehicle
  records the arrival's mileage — and a departure's, when the car already left — on the record, each
  with its own day (criterion 4).
"""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.aftersales.models.service_order import ServiceOrder
from app.aftersales.models.service_stay import ServiceOrderStay, ServiceStay
from app.aftersales.services import service_order as orders
from app.aftersales.services import stays
from app.core.base import utcnow
from app.core.concurrency import check_version
from app.core.errors import ConflictError
from app.core.outbox import OutboxEvent, publish
from app.vehicle.public import assign_vin_to_record_configuration, get_vehicle_summaries

VEHICLE_IDENTIFIED_EVENT = "aftersales.service_order.vehicle_identified"
STAY_VEHICLE_IDENTIFIED_EVENT = "aftersales.service_stay.vehicle_identified"


def _refuse(order: ServiceOrder) -> uuid.UUID:
    orders.refuse_frozen(order)
    if order.vehicle_id is not None or order.vehicle_configuration_id is None:
        raise ConflictError(
            f"The car on service order {order.order_number} already has its VIN.",
            details={"reason": "service_order_vin_present"},
        )
    return order.vehicle_configuration_id


def enter_vin(
    db: Session, *, tenant_id: uuid.UUID, order_id: uuid.UUID, expected_version: int, vin: str, actor_id: uuid.UUID
) -> ServiceOrder:
    """Criterion 3: the order's car gets its VIN, finds or creates its record, and every order and
    stay of that car (this Betrieb) points to it from now on. Commits."""

    order = orders.get_order_or_404(db, tenant_id=tenant_id, order_id=order_id)
    configuration_id = _refuse(order)
    check_version(order.version, expected_version, entity_name="Service order")
    db.rollback()  # nothing held while Vehicle works on its own sessions

    # 1. Vehicle's half: the record, found or created; the configuration linked to it.
    assigned = assign_vin_to_record_configuration(
        db, tenant_id=tenant_id, configuration_id=configuration_id, vin=vin, actor_id=actor_id
    )
    vehicle_id = assigned.vehicle_id

    # 2. Aftersales' half: the locks in ADR-237's order, then the rows read afresh.
    orders.lock_order_configuration(db, configuration_id)
    orders.lock_order_vehicle(db, vehicle_id)
    orders.lock_stay_car(db, tenant_id=tenant_id, car=orders.CarRef(configuration_id=configuration_id))
    orders.lock_stay_car(db, tenant_id=tenant_id, car=orders.CarRef(vehicle_id=vehicle_id))
    order = orders.get_order_or_404(db, tenant_id=tenant_id, order_id=order_id, lock=True)
    if order.vehicle_id is not None:
        # Another desk entered it first (the same VIN reached the same record): nothing to do here.
        db.rollback()
        raise ConflictError(
            f"The car on service order {order.order_number} already has its VIN.",
            details={"reason": "service_order_vin_present"},
        )
    check_version(order.version, expected_version, entity_name="Service order")
    summary = get_vehicle_summaries(db, [vehicle_id]).get(vehicle_id)
    label = orders.vehicle_label(summary) if summary is not None else None
    now = utcnow()

    _rekey_stays(db, tenant_id=tenant_id, configuration_id=configuration_id, vehicle_id=vehicle_id, label=label)

    moved = list(
        db.scalars(
            select(ServiceOrder)
            .where(
                ServiceOrder.tenant_id == tenant_id,
                ServiceOrder.vehicle_configuration_id == configuration_id,
                ServiceOrder.vehicle_id.is_(None),
            )
            .order_by(ServiceOrder.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    )
    for row in moved:
        before = orders.snapshot(row)
        row.vehicle_id = vehicle_id
        if label is not None:
            row.vehicle_label, row.vehicle_label_refreshed_at = label, now
        orders.record_order_change(
            db, row, action="service_order_vin_entered", actor_id=actor_id, before=before, after=orders.snapshot(row),
            reason=None if row.id == order.id else f"the VIN was entered on service order {order.order_number}",
        )
        orders.publish_order_fact(db, row, VEHICLE_IDENTIFIED_EVENT)
    db.commit()
    db.refresh(order)
    return order


def _rekey_stays(
    db: Session, *, tenant_id: uuid.UUID, configuration_id: uuid.UUID, vehicle_id: uuid.UUID, label: str | None
) -> None:
    """The configuration's stays take the record. A running one meets the record's running stay
    here, if any: its orders join that stay and it ends as a row (KAN-860's rule, check 23) — its
    arrival's mileage still reaches the record. Flushes only."""

    now = utcnow()
    kept = db.scalar(
        select(ServiceStay)
        .where(ServiceStay.tenant_id == tenant_id, ServiceStay.vehicle_id == vehicle_id, ServiceStay.departed_at.is_(None))
        .with_for_update()
    )
    for stay in db.scalars(
        select(ServiceStay)
        .where(
            ServiceStay.tenant_id == tenant_id,
            ServiceStay.vehicle_configuration_id == configuration_id,
            ServiceStay.vehicle_id.is_(None),
        )
        .order_by(ServiceStay.id)
        .with_for_update()
    ).all():
        joins = stay.departed_at is None and kept is not None
        if not joins:
            stay.vehicle_id = vehicle_id
            if label is not None:
                stay.vehicle_label, stay.vehicle_label_refreshed_at = label, now
            db.flush()
        # Its readings reach the record either way (the row that joins is never re-keyed: one running
        # stay per car and Betrieb, the partial unique index, holds throughout).
        _publish_stay(db, stay, vehicle_id=vehicle_id)
        if not joins:
            continue
        assert kept is not None
        # One car in the house twice: this stay's orders join the record's running stay.
        held = set(db.scalars(select(ServiceOrderStay.service_order_id).where(ServiceOrderStay.stay_id == kept.id)))
        for link in db.scalars(select(ServiceOrderStay).where(ServiceOrderStay.stay_id == stay.id)).all():
            if link.service_order_id in held:
                db.delete(link)
            else:
                link.stay_id = kept.id
        db.flush()
        db.delete(stay)
    db.flush()


def _publish_stay(db: Session, stay: ServiceStay, *, vehicle_id: uuid.UUID) -> None:
    payload = stays.stay_payload(stay)
    payload["vehicleId"] = str(vehicle_id)
    publish(
        db,
        OutboxEvent(
            event_type=STAY_VEHICLE_IDENTIFIED_EVENT,
            tenant_id=stay.tenant_id,
            producer=orders.PRODUCER,
            aggregate_type=stays.ENTITY_TYPE,
            aggregate_id=stay.id,
            payload=payload,
        ),
    )
