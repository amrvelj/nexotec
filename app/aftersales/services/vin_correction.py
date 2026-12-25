"""«VIN korrigieren» on the workshop order (KAN-935, ruling 234; ADR-242, model: KAN-353/557 in Stock).

A VIN typed wrong with «VIN eintragen» or «Fahrzeug ist da» (`vin_arrival.py`) puts the car's orders,
stays, planner bookings and mileages on another car's record. The role aftersales and the dealer
manager correct it with a reason, **while the car is in the house and nothing on its orders is ready
for billing**. In two halves (ADR-047, rule 12), like the entry:

1. **Vehicle's half** (`vehicle.public.correct_record_configuration_vin`, its own sessions): the
   configuration takes the corrected VIN and that car's record, compare-and-set on the wrong one.
2. **Aftersales' half** (`_follow`), one transaction under ADR-237's lock order: the orders and the
   stay name the corrected record. If it fails, `_take_back` puts Vehicle's half back.

**Which orders follow.** Every order naming the configuration is this car's: it always follows. The
stay may hold more — orders naming the wrong record itself, since every open order of a car in the
house is held by its stay (decision 61). They are this car's (opened for it after the wrong entry) or
the other car's, which really has that VIN. The desk sees them and confirms (as for the entry,
ADR-242 T16, T22): `also_order_ids`, None = the ones proposed here. An order that does not follow keeps
the record it names and leaves the stay.

**Which stay is this car's.** The one received for it: before its VIN (the stay names the
configuration), or after (the arrival is in the history of an order naming the configuration, and was
received on one of the orders that follow, `receivedOnOrderId`). It is re-keyed, or joins a running
stay the corrected record has here (check 23). A stay the *other* car was received for, before the
entry or after it, only holds these orders: they leave it, and this car's own arrival, if the entry
ended it in that stay, is set up again as the history recorded it.

Facts, in the same transaction: `aftersales.service_order.vehicle_identified` per order that followed
(`fromCarId`, `formerCarIds`: Planning moves its bookings) and `aftersales.service_stay.vehicle_identified`
per stay (`correctedFromVehicleId`: Vehicle moves its mileages).
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import logging
import uuid
from collections.abc import Collection, Iterable, Sequence

from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from app.aftersales.models.service_order import ServiceOrder, ServiceOrderState
from app.aftersales.models.service_stay import ArrivalChannel, ServiceOrderStay, ServiceStay
from app.aftersales.services import service_order as orders
from app.aftersales.services.vin_arrival import (
    VEHICLE_IDENTIFIED_EVENT,
    _end_stay_in,
    _hold_in_running_stay,
    _orders_changed,
    _publish_stay,
    lock_vin_entry,
)
from app.core.audit import list_audit_events
from app.core.audit_model import AuditEvent
from app.core.base import utcnow
from app.core.concurrency import check_version
from app.core.errors import ConflictError
from app.vehicle.public import (
    ConfigurationVinCorrected,
    correct_record_configuration_vin,
    current_mileage,
    get_vehicle_summaries,
    resolve_merged_vehicle_id,
    revert_record_configuration_vin_correction,
)

logger = logging.getLogger(__name__)

CORRECTED_ACTION = "service_order_vin_corrected"
_VIN_ACTIONS = ("service_order_vin_entered", CORRECTED_ACTION)
_TAKEN_BACK = "The workshop's orders could not follow the corrected VIN; it was taken back."


# --- the refusals ---------------------------------------------------------------------------------


def _refuse(order: ServiceOrder) -> uuid.UUID:
    """What the order alone answers; the configuration its VIN was entered on."""

    orders.refuse_frozen(order)
    if order.vehicle_id is None:
        raise ConflictError(
            f"The car on service order {order.order_number} has no VIN yet: enter it.",
            details={"reason": "service_order_vin_correction_no_vin"},
        )
    if order.vehicle_configuration_id is None:
        raise ConflictError(
            f"The car on service order {order.order_number} was chosen among the vehicles; no VIN was entered here.",
            details={"reason": "service_order_vin_not_entered_here"},
        )
    return order.vehicle_configuration_id


@dataclasses.dataclass(frozen=True)
class _Car:
    """The car whose VIN was entered on the order's configuration, as this Betrieb holds it."""

    # Every order naming the configuration, and further ones its running stay holds; in id order.
    named: list[ServiceOrder]
    others: list[ServiceOrder]
    # The others opened for this car, as far as the orders' history tells.
    proposed: set[uuid.UUID]
    running: ServiceStay | None
    # The running stay is this car's own, not one the other car was received for (`_judged`).
    own: bool
    # stay id -> its arrival in the history of an order naming the configuration.
    arrivals: dict[uuid.UUID, AuditEvent]


def _history(db: Session, order: ServiceOrder) -> list[AuditEvent]:
    return list_audit_events(db, entity_type=orders.ENTITY_TYPE, entity_id=order.id, tenant_id=order.tenant_id)


def _judged(car: _Car, mine: set[uuid.UUID]) -> _Car:
    """`car` with the arrivals and the running stay that are its own when the orders `mine` are: a car
    received on another order is the other one. An arrival that names no order was before the VIN, or
    is older than the key (`stays.receive_car`)."""

    arrivals = {
        stay_id: event
        for stay_id, event in car.arrivals.items()
        if (received_on := (event.after or {}).get("receivedOnOrderId")) is None or uuid.UUID(received_on) in mine
    }
    own = car.running is not None and (
        car.running.vehicle_configuration_id == car.named[0].vehicle_configuration_id or car.running.id in arrivals
    )
    return dataclasses.replace(car, own=own, arrivals=arrivals)


def _car(db: Session, order: ServiceOrder) -> _Car:
    named = list(
        db.scalars(
            select(ServiceOrder)
            .where(
                ServiceOrder.tenant_id == order.tenant_id,
                ServiceOrder.vehicle_configuration_id == order.vehicle_configuration_id,
            )
            .order_by(ServiceOrder.id)
        )
    )
    arrivals = {
        uuid.UUID(event.after["stayId"]): event
        for row in named
        for event in _history(db, row)
        if event.action == "service_order_car_arrived" and event.after
    }
    running = db.scalar(
        select(ServiceStay)
        .join(ServiceOrderStay, ServiceOrderStay.stay_id == ServiceStay.id)
        .where(ServiceOrderStay.service_order_id == order.id, ServiceStay.departed_at.is_(None))
    )
    if running is None:
        return _Car(named=named, others=[], proposed=set(), running=None, own=False, arrivals=arrivals)
    others = [
        row
        for row in db.scalars(
            select(ServiceOrder)
            .join(ServiceOrderStay, ServiceOrderStay.service_order_id == ServiceOrder.id)
            .where(ServiceOrderStay.stay_id == running.id)
            .order_by(ServiceOrder.id)
        )
        if row.vehicle_configuration_id != order.vehicle_configuration_id
    ]
    entered_at = max((e.created_at for e in _history(db, order) if e.action in _VIN_ACTIONS), default=None)
    numbers = {row.order_number for row in named}
    proposed = {
        row.id
        for row in others
        if entered_at is None
        or row.created_at > entered_at
        # Followed an earlier correction of this car.
        or any((e.after or {}).get("vinCorrectedOn") in numbers for e in _history(db, row) if e.action == CORRECTED_ACTION)
    }
    car = _Car(named=named, others=others, proposed=proposed, running=running, own=False, arrivals=arrivals)
    if _judged(car, {row.id for row in named} | proposed).own:
        return car
    return dataclasses.replace(car, proposed=set())  # the other car is here: what was opened since is its own


def _refuse_car(order: ServiceOrder, car: _Car) -> None:
    if car.running is None:
        raise ConflictError(
            f"{order.vehicle_label} is not here: its VIN is corrected while the car is in the house.",
            details={"reason": "service_order_vin_correction_car_not_here"},
        )
    ready = sorted(
        row.order_number for row in [*car.named, *car.others] if row.state is ServiceOrderState.READY_FOR_BILLING
    )
    if ready:
        raise ConflictError(
            f"Ready for billing already: {', '.join(ready)}. Take that back before the VIN is corrected.",
            details={"reason": "service_order_vin_correction_ready_for_billing", "orderNumbers": ready},
        )


def _follows(
    order: ServiceOrder, car: _Car, *, also: Collection[uuid.UUID] | None, shown: Collection[uuid.UUID] | None
) -> set[uuid.UUID]:
    """The further orders of the stay that follow; 409 when the desk saw another list (ADR-242 T22)."""

    listed = {row.id for row in [*car.named, *car.others]} - {order.id}
    if shown is not None and set(shown) - {order.id} != listed:
        raise _orders_changed()
    if also is None:
        return car.proposed
    if not set(also) - {order.id} <= listed:
        raise _orders_changed()
    return {row.id for row in car.others if row.id in set(also)}


# --- the correction -------------------------------------------------------------------------------


def correct_vin(
    db: Session,
    *,
    tenant_id: uuid.UUID,
    order_id: uuid.UUID,
    expected_version: int,
    new_vin: str,
    reason: str,
    actor_id: uuid.UUID,
    also_order_ids: Collection[uuid.UUID] | None = None,
    shown_order_ids: Collection[uuid.UUID] | None = None,
) -> ServiceOrder:
    """The order's car is the one `new_vin` names. Commits."""

    order = orders.get_order_or_404(db, tenant_id=tenant_id, order_id=order_id)
    configuration_id = _refuse(order)
    # KAN-938: one entry or correction per car at a time, Vehicle's half included (`lock_vin_entry`).
    db.rollback()
    lock_vin_entry(db, configuration_id)
    order = orders.get_order_or_404(db, tenant_id=tenant_id, order_id=order_id)
    if _refuse(order) != configuration_id:
        raise _orders_changed()
    check_version(order.version, expected_version, entity_name="Service order")
    # Judged before Vehicle writes anything, and again under every lock.
    car = _car(db, order)
    _refuse_car(order, car)
    _follows(order, car, also=also_order_ids, shown=shown_order_ids)
    assert order.vehicle_id is not None  # `_refuse`

    corrected = correct_record_configuration_vin(
        db,
        tenant_id=tenant_id,
        configuration_id=configuration_id,
        from_vehicle_id=order.vehicle_id,
        new_vin=new_vin,
        reason=reason,
        actor_id=actor_id,
    )
    try:
        order = _follow(
            db,
            tenant_id=tenant_id,
            order_id=order_id,
            expected_version=expected_version,
            configuration_id=configuration_id,
            wrong_id=order.vehicle_id,
            vehicle_id=corrected.vehicle_id,
            reason=reason,
            also_order_ids=also_order_ids,
            shown_order_ids=shown_order_ids,
            actor_id=actor_id,
        )
        db.commit()
    except BaseException:
        db.rollback()
        try:
            _take_back(db, tenant_id=tenant_id, order_id=order_id, corrected=corrected, actor_id=actor_id)
        except Exception:  # the original error is the one to report; the nightly reconciliation reports the rest
            logger.exception("KAN-935: the corrected VIN of configuration %s could not be taken back", configuration_id)
        raise
    db.refresh(order)
    return order


def _take_back(
    db: Session, *, tenant_id: uuid.UUID, order_id: uuid.UUID, corrected: ConfigurationVinCorrected, actor_id: uuid.UUID
) -> None:
    """The compensation. Judged on the order as it stands now, under the entry's lock: a commit that
    landed although its answer was lost, or another desk that finished the correction since the rollback
    let the lock go, leaves the order on the corrected record — then Vehicle's half is right."""

    lock_vin_entry(db, corrected.configuration_id)
    order = orders.get_order_or_404(db, tenant_id=tenant_id, order_id=order_id)
    followed = order.vehicle_id is not None and resolve_merged_vehicle_id(
        db, order.vehicle_id
    ) == resolve_merged_vehicle_id(db, corrected.vehicle_id)
    if not followed:
        revert_record_configuration_vin_correction(
            db, tenant_id=tenant_id, corrected=corrected, reason=_TAKEN_BACK, actor_id=actor_id
        )
    db.rollback()  # lets the lock go; nothing was written here


def _lock_both_cars(
    db: Session, *, configuration_id: uuid.UUID, wrong_id: uuid.UUID, vehicle_id: uuid.UUID
) -> uuid.UUID:
    """The configuration's lock, then both records' merge locks in id order (ADR-237 (2)); a corrected
    record merged meanwhile is followed, as `vin_arrival._lock_cars` does. A wrong one merged meanwhile
    is seen on the order: the merge's consumer moved it, so its version did too."""

    for attempt in range(3):
        if attempt:
            lock_vin_entry(db, configuration_id)
        orders.lock_order_configuration(db, configuration_id)
        for locked in sorted({wrong_id, vehicle_id}):
            orders.lock_order_vehicle(db, locked)
        alive = resolve_merged_vehicle_id(db, vehicle_id)
        if alive == vehicle_id:
            return vehicle_id
        db.rollback()  # never wait on another merge lock while holding these
        vehicle_id = alive
    raise ConflictError(
        "The car's record changed while the VIN was being corrected — try again.",
        details={"reason": "service_order_car_changed"},
    )


def _follow(
    db: Session,
    *,
    tenant_id: uuid.UUID,
    order_id: uuid.UUID,
    expected_version: int,
    configuration_id: uuid.UUID,
    wrong_id: uuid.UUID,
    vehicle_id: uuid.UUID,
    reason: str,
    also_order_ids: Collection[uuid.UUID] | None,
    shown_order_ids: Collection[uuid.UUID] | None,
    actor_id: uuid.UUID,
) -> ServiceOrder:
    """Aftersales' half under its locks. Flushes only; `correct_vin` commits."""

    vehicle_id = _lock_both_cars(db, configuration_id=configuration_id, wrong_id=wrong_id, vehicle_id=vehicle_id)
    orders.lock_stay_car(db, tenant_id=tenant_id, car=orders.CarRef(configuration_id=configuration_id))
    for car_id in sorted({wrong_id, vehicle_id}):
        orders.lock_stay_car(db, tenant_id=tenant_id, car=orders.CarRef(vehicle_id=car_id))
    db.expire_all()  # what was read before the waits is judged again, afresh
    own_running = (
        select(ServiceStay.id)
        .join(ServiceOrderStay, ServiceOrderStay.stay_id == ServiceStay.id)
        .where(ServiceOrderStay.service_order_id == order_id, ServiceStay.departed_at.is_(None))
    )
    locked = list(
        db.scalars(
            select(ServiceOrder)
            .where(
                ServiceOrder.tenant_id == tenant_id,
                or_(
                    ServiceOrder.vehicle_configuration_id == configuration_id,
                    ServiceOrder.id.in_(
                        select(ServiceOrderStay.service_order_id).where(ServiceOrderStay.stay_id.in_(own_running))
                    ),
                    and_(ServiceOrder.vehicle_id == vehicle_id, ServiceOrder.state.in_(orders.OPEN_STATES)),
                ),
            )
            .order_by(ServiceOrder.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    )
    order = next((row for row in locked if row.id == order_id), None)
    if order is None or _refuse(order) != configuration_id:
        raise _orders_changed()
    check_version(order.version, expected_version, entity_name="Service order")
    car = _car(db, order)
    _refuse_car(order, car)
    follows = _follows(order, car, also=also_order_ids, shown=shown_order_ids)
    moving = [*car.named, *(row for row in car.others if row.id in follows)]
    moving_ids = {row.id for row in moving}
    car = _judged(car, moving_ids)

    summary = get_vehicle_summaries(db, [vehicle_id]).get(vehicle_id)
    label = orders.vehicle_label(summary) if summary is not None else order.vehicle_label
    left = _move_stays(
        db, order=order, car=car, vehicle_id=vehicle_id, wrong_id=wrong_id, label=label, moving_ids=moving_ids
    )
    on_this_order = {"vinCorrectedOn": order.order_number}
    now = utcnow()
    for row in moving:
        before, left_car_id, history = orders.snapshot(row), orders.planner_car_id(row), _history(db, row)
        row.vehicle_id = vehicle_id
        row.vehicle_label, row.vehicle_label_refreshed_at = label, now
        db.flush()
        joined = _hold_in_running_stay(db, row, vehicle_id=vehicle_id, actor_id=actor_id)
        orders.record_order_change(
            db,
            row,
            action=CORRECTED_ACTION,
            actor_id=actor_id,
            before=before,
            after={
                **orders.snapshot(row),
                **({"stayId": str(joined)} if joined else {}),
                **({} if row.id == order.id else on_this_order),
            },
            reason=reason,
        )
        orders.publish_order_fact(
            db,
            row,
            VEHICLE_IDENTIFIED_EVENT,
            from_car_id=left_car_id,
            former_car_ids=_former_car_ids(history, left_car_id) - {vehicle_id},
        )
    for row in locked:
        if row.id in moving_ids:
            continue
        if row.id in left:
            # The other car's: it keeps its record and is not in the house.
            orders.record_order_change(
                db,
                row,
                action="service_order_left_stay",
                actor_id=actor_id,
                before={"stayId": str(left[row.id])},
                after={"toldApartFrom": order.order_number, **on_this_order},
            )
        elif row.vehicle_id == vehicle_id:
            # The corrected record's own open order, not yet held by the stay it has here now (decision 61).
            joined = _hold_in_running_stay(db, row, vehicle_id=vehicle_id, actor_id=actor_id)
            if joined:
                orders.record_order_change(
                    db,
                    row,
                    action="service_order_joined_stay",
                    actor_id=actor_id,
                    after={"stayId": str(joined), **on_this_order},
                )
    db.flush()
    return order


def _former_car_ids(history: Iterable[AuditEvent], left_car_id: uuid.UUID) -> set[uuid.UUID]:
    """Every car the order named before this correction (`planner_car_id` then), from its history."""

    former = {left_car_id}
    for event in history:
        named = (event.before or {}).get("vehicleId") or (event.before or {}).get("vehicleConfigurationId")
        if named:
            former.add(uuid.UUID(named))
    return former


# --- the stays ------------------------------------------------------------------------------------


def _links(db: Session, stay_id: uuid.UUID) -> Sequence[ServiceOrderStay]:
    return db.scalars(select(ServiceOrderStay).where(ServiceOrderStay.stay_id == stay_id)).all()


def _move_stays(
    db: Session,
    *,
    order: ServiceOrder,
    car: _Car,
    vehicle_id: uuid.UUID,
    wrong_id: uuid.UUID,
    label: str,
    moving_ids: set[uuid.UUID],
) -> dict[uuid.UUID, uuid.UUID]:
    """This car's stays name the corrected record (module docstring). Flushes only; returns, for each
    order told apart, the stay it left."""

    left: dict[uuid.UUID, uuid.UUID] = {}
    kept = db.scalar(
        select(ServiceStay)
        .where(
            ServiceStay.tenant_id == order.tenant_id,
            ServiceStay.vehicle_id == vehicle_id,
            ServiceStay.departed_at.is_(None),
        )
        .with_for_update()
    )
    assert car.running is not None  # `_refuse_car`
    if not car.own:
        restored = _arrival_ended_in_another_stay(db, order=order, car=car, vehicle_id=vehicle_id, label=label)
        links = [link for link in _links(db, car.running.id) if link.service_order_id in moving_ids]
        if restored is not None:
            _publish_stay(db, restored, vehicle_id=vehicle_id, corrected_from=wrong_id)
            if kept is None:
                db.add(restored)
                db.flush()
        target = kept or restored
        held = {link.service_order_id for link in _links(db, kept.id)} if kept is not None else set()
        for link in links:
            if target is None or link.service_order_id in held:
                db.delete(link)
            else:
                link.stay_id = target.id
        db.flush()

    own_stays = db.scalars(
        select(ServiceStay)
        .where(
            ServiceStay.tenant_id == order.tenant_id,
            or_(
                ServiceStay.vehicle_configuration_id == order.vehicle_configuration_id,
                ServiceStay.id.in_(car.arrivals),
            ),
            ServiceStay.vehicle_id.is_distinct_from(vehicle_id),
        )
        .order_by(ServiceStay.id)
        .with_for_update()
    ).all()
    for stay in own_stays:
        apart = [link for link in _links(db, stay.id) if link.service_order_id not in moving_ids]
        if stay.departed_at is not None and apart:
            continue  # a past stay that was the other car's too: it stays as it was
        for link in apart:
            left[link.service_order_id] = stay.id
            db.delete(link)
        db.flush()
        _publish_stay(db, stay, vehicle_id=vehicle_id, corrected_from=wrong_id)
        if stay.departed_at is None and kept is not None:
            _end_stay_in(db, stay, kept=kept)
            continue
        stay.vehicle_id = vehicle_id
        stay.vehicle_label, stay.vehicle_label_refreshed_at = label, utcnow()
        if stay.departed_at is None:
            stay.previous_mileage = current_mileage(db, vehicle_id)
        db.flush()
    return left


def _arrival_ended_in_another_stay(
    db: Session, *, order: ServiceOrder, car: _Car, vehicle_id: uuid.UUID, label: str
) -> ServiceStay | None:
    """The stay this car's own arrival began, which the wrong entry ended in the other car's running
    stay (`_end_stay_in`), as the history recorded it and under its own id — its mileage is known by it.
    Not added; None when this car was never received here."""

    known = set(db.scalars(select(ServiceStay.id).where(ServiceStay.id.in_(car.arrivals))))
    gone = [(event.created_at, stay_id) for stay_id, event in car.arrivals.items() if stay_id not in known]
    if not gone:
        return None
    arrived_at, stay_id = max(gone)
    event = car.arrivals[stay_id]
    received = next(row for row in car.named if row.id == event.entity_id)
    after = event.after or {}
    return ServiceStay(
        id=stay_id,
        tenant_id=order.tenant_id,
        vehicle_id=vehicle_id,
        vehicle_configuration_id=order.vehicle_configuration_id,
        vehicle_label=label,
        vehicle_label_refreshed_at=utcnow(),
        location_id=received.location_id,
        location_label=received.location_label,
        location_label_refreshed_at=received.location_label_refreshed_at,
        parking_place=after.get("parkingPlace"),
        key_tag=after.get("keyTag"),
        arrived_at=arrived_at,
        arrived_by=event.actor_id,
        arrival_channel=ArrivalChannel(after.get("channel", ArrivalChannel.DESK)),
        arrival_mileage=after["mileage"],
        previous_mileage=current_mileage(db, vehicle_id),
        arrival_remark=after.get("remark"),
        created_by=event.actor_id,
        updated_by=event.actor_id,
    )


# --- what the dialog shows --------------------------------------------------------------------------


@dataclasses.dataclass(frozen=True)
class CorrectionOrder:
    """Another order of the car or of its stay, as «VIN korrigieren» lists it (plain values)."""

    id: uuid.UUID
    order_number: str
    state: ServiceOrderState
    contact_label: str
    order_date: dt.date
    # Names the car the VIN was entered on: follows, whatever the desk ticks.
    always_follows: bool
    proposed: bool


@dataclasses.dataclass(frozen=True)
class CorrectionScope:
    vin: str | None
    orders: list[CorrectionOrder]


def correction_scope(db: Session, *, tenant_id: uuid.UUID, order_id: uuid.UUID) -> CorrectionScope:
    """The VIN the car carries now and the other orders the correction reaches, by order number —
    exactly the list `correct_vin` judges `shown_order_ids` against. Both empty where no VIN was
    entered on the order. 404 another Betrieb's order (rule 7)."""

    order = orders.get_order_or_404(db, tenant_id=tenant_id, order_id=order_id)
    if order.vehicle_id is None or order.vehicle_configuration_id is None:
        return CorrectionScope(vin=None, orders=[])
    car = _car(db, order)
    summary = get_vehicle_summaries(db, [order.vehicle_id]).get(order.vehicle_id)
    named_ids = {row.id for row in car.named}
    return CorrectionScope(
        vin=summary.vin if summary is not None else None,
        orders=[
            CorrectionOrder(
                id=row.id,
                order_number=row.order_number,
                state=row.state,
                contact_label=row.contact_label,
                order_date=row.order_date,
                always_follows=row.id in named_ids,
                proposed=row.id in named_ids or row.id in car.proposed,
            )
            for row in sorted([*car.named, *car.others], key=lambda row: row.order_number)
            if row.id != order.id
        ],
    )
