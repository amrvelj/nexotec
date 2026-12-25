"""«VIN korrigieren» on the workshop order (KAN-935, ruling 234; ADR-242, model: KAN-353/557 in Stock).

A VIN typed wrong with «VIN eintragen» or «Fahrzeug ist da» (`vin_arrival.py`) puts the car's orders,
stays, planner bookings and mileages on another car's record. The role aftersales and the dealer
manager correct it with a reason, **while the car is in the house and nothing on its orders is ready
for billing**. In two halves (ADR-047, rule 12), like the entry:

1. **Vehicle's half** (`vehicle.public.correct_record_configuration_vin`, its own sessions): each
   configuration that moves takes the corrected VIN and that car's record, compare-and-set on the wrong one.
2. **Aftersales' half** (`_follow`), one transaction under ADR-237's lock order: the orders and the
   stays name the corrected record. If a part of either half fails, `_take_back` puts every configuration back.

**Which orders follow.** Every order naming the order's configuration is this car's: it always follows.
Further orders name the wrong record too: this car's (opened for it after the wrong entry, or the car
was typed a second time and got the same VIN) or the other car's, which really has that VIN. The desk
sees them and confirms (as for the entry, ADR-242 T16, T22): `also_order_ids`, None = the ones
proposed here (`_car`). Shown is every order of the running stay (decision 61), and of the past visits
of this car those opened since the entry or with a car typed for themselves. An order with a
configuration of its own brings every order naming it, and has that configuration corrected with it:
order and configuration never name two cars. An order that does not follow keeps the record it names
and leaves the running stay.

**«Rechnungsbereit» stops it** (ruling 234) on every order that follows, on every order of the running
stay, and on one opened since the entry that a visit received for this configuration held. An older
order of such a visit that named the record from the start is the other car's: it is not shown and
stays as it was handed over.

**Which stays are this car's** (`_this_cars`). The ones it was received for: before its VIN (the stay
names a configuration that moves), or after (`receivedOnOrderId` in the arrival's history names an order
that follows). The running one is re-keyed, or joins a running stay the corrected record has here (check
23); a past one is re-keyed with both its mileages. In a running stay the *other* car was received for,
before the entry or after it, these orders are only held: they leave it, and this car's own arrival, if
the entry ended it in that stay, is set up again as the history recorded it.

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
class _Arrival:
    event: AuditEvent
    # The order the car was received on. A history from before the VIN, or older than the key
    # (`stays.receive_car`), does not say it: then every order the arrival is written on.
    received_on: frozenset[uuid.UUID]


@dataclasses.dataclass(frozen=True)
class _Car:
    """The car whose VIN was entered on the order's configuration, as this Betrieb holds it."""

    # Every order naming the configuration, and the further ones the desk is shown; in id order.
    named: list[ServiceOrder]
    others: list[ServiceOrder]
    # The others opened for this car, as far as the orders' history tells.
    proposed: set[uuid.UUID]
    # The others that are or were here in one stay with this car: ready for billing they stop the
    # correction, whatever the desk ticks.
    here_together: set[uuid.UUID]
    running: ServiceStay | None
    # Every stay naming the wrong record or the configuration; and stay id -> its arrival, of stays
    # that were ended in another one too.
    stays: list[ServiceStay]
    arrivals: dict[uuid.UUID, _Arrival]


def _history(db: Session, order: ServiceOrder) -> list[AuditEvent]:
    return list_audit_events(db, entity_type=orders.ENTITY_TYPE, entity_id=order.id, tenant_id=order.tenant_id)


def _configurations(rows: Iterable[ServiceOrder]) -> set[uuid.UUID]:
    return {row.vehicle_configuration_id for row in rows if row.vehicle_configuration_id is not None}


def _this_cars(
    rows: Collection[ServiceOrder], *, stays: Iterable[ServiceStay], arrivals: dict[uuid.UUID, _Arrival]
) -> set[uuid.UUID]:
    """The stays this car was received for when its orders are `rows`: a car received on another order is
    the other one. Before the VIN every order an arrival is written on names the car's configuration."""

    configurations = _configurations(rows)
    identified = {row.id for row in rows if row.vehicle_configuration_id is not None}
    every = {row.id for row in rows}
    return {stay.id for stay in stays if stay.vehicle_configuration_id in configurations} | {
        stay_id
        for stay_id, arrival in arrivals.items()
        if arrival.received_on & identified or arrival.received_on <= every
    }


def _corrected_on(order: ServiceOrder, history: Iterable[AuditEvent]) -> set[str]:
    """The orders whose correction this order followed, its own included, by number."""

    return {
        (event.after or {}).get("vinCorrectedOn") or order.order_number
        for event in history
        if event.action == CORRECTED_ACTION
    }


def _car(db: Session, order: ServiceOrder) -> _Car:
    # Every order naming the wrong record: this car's, and the other car's.
    rows = list(
        db.scalars(
            select(ServiceOrder)
            .where(
                ServiceOrder.tenant_id == order.tenant_id,
                or_(
                    ServiceOrder.vehicle_configuration_id == order.vehicle_configuration_id,
                    ServiceOrder.vehicle_id == order.vehicle_id,
                ),
            )
            .order_by(ServiceOrder.id)
        )
    )
    named = [row for row in rows if row.vehicle_configuration_id == order.vehicle_configuration_id]
    stays = list(
        db.scalars(
            select(ServiceStay)
            .where(
                ServiceStay.tenant_id == order.tenant_id,
                or_(
                    ServiceStay.vehicle_configuration_id == order.vehicle_configuration_id,
                    ServiceStay.vehicle_id == order.vehicle_id,
                ),
            )
            .order_by(ServiceStay.id)
        )
    )
    stays_of: dict[uuid.UUID, set[uuid.UUID]] = {row.id: set() for row in rows}
    for order_id, stay_id in db.execute(
        select(ServiceOrderStay.service_order_id, ServiceOrderStay.stay_id).where(
            ServiceOrderStay.service_order_id.in_(stays_of)
        )
    ):
        stays_of[order_id].add(stay_id)
    running = next((stay for stay in stays if stay.departed_at is None and stay.id in stays_of[order.id]), None)
    if running is None:
        return _Car(
            named=named, others=[], proposed=set(), here_together=set(), running=None, stays=stays, arrivals={}
        )

    history = {row.id: _history(db, row) for row in rows}
    arrivals: dict[uuid.UUID, _Arrival] = {}
    for row in rows:
        for event in history[row.id]:
            if event.action != "service_order_car_arrived" or not event.after:
                continue
            stay_id, received_on = uuid.UUID(event.after["stayId"]), event.after.get("receivedOnOrderId")
            written_on = arrivals[stay_id].received_on if stay_id in arrivals else frozenset()
            arrivals[stay_id] = _Arrival(
                event=event, received_on=frozenset({uuid.UUID(received_on)}) if received_on else written_on | {row.id}
            )

    entered_at = max((e.created_at for e in history[order.id] if e.action in _VIN_ACTIONS), default=None)
    corrected_on = set().union(*(_corrected_on(row, history[row.id]) for row in named))
    further = [row for row in rows if row.vehicle_configuration_id != order.vehicle_configuration_id]
    # Moved with this car once, as the desk confirmed; opened since the VIN was entered; or a car typed
    # for itself that got the same VIN — this one typed again, or the other.
    together = [row for row in further if _corrected_on(row, history[row.id]) & corrected_on]
    since = [row for row in further if entered_at is None or row.created_at > entered_at]
    typed = [row for row in further if row.vehicle_configuration_id is not None]

    def held(among: list[ServiceOrder], *, by_stays_of: list[ServiceOrder]) -> set[uuid.UUID]:
        this_cars = _this_cars(by_stays_of, stays=stays, arrivals=arrivals)
        return {row.id for row in among if stays_of[row.id] & this_cars}

    def whole(ids: set[uuid.UUID]) -> set[uuid.UUID]:
        """With every order naming a configuration one of them names: they are one car's."""

        configurations = _configurations(row for row in further if row.id in ids)
        return ids | {row.id for row in further if row.vehicle_configuration_id in configurations}

    in_running = {row.id for row in further if running.id in stays_of[row.id]}
    known, any_further = [*together, *since], [*together, *since, *typed]
    # A visit received for a typed car proves nothing about this one: its orders are shown, not proposed.
    proves = [*named, *together, *(row for row in since if row.vehicle_configuration_id is None)]
    shown = whole(in_running | held(any_further, by_stays_of=[*named, *any_further]))
    return _Car(
        named=named,
        others=[row for row in further if row.id in shown],
        proposed=whole(held(known, by_stays_of=proves)),
        here_together=in_running | held(known, by_stays_of=named),
        running=running,
        stays=stays,
        arrivals=arrivals,
    )


def _orders_that_move(
    order: ServiceOrder, car: _Car, *, also: Collection[uuid.UUID] | None, shown: Collection[uuid.UUID] | None
) -> list[ServiceOrder]:
    """This car's orders as the desk confirmed them, or what the car and its orders answer (ruling 234)."""

    if car.running is None:
        raise ConflictError(
            f"{order.vehicle_label} is not here: its VIN is corrected while the car is in the house.",
            details={"reason": "service_order_vin_correction_car_not_here"},
        )
    follows = _follows(order, car, also=also, shown=shown)
    ready = sorted(
        row.order_number
        for row in [*car.named, *(row for row in car.others if row.id in follows | car.here_together)]
        if row.state is ServiceOrderState.READY_FOR_BILLING
    )
    if ready:
        raise ConflictError(
            f"Ready for billing already: {', '.join(ready)}. Take that back before the VIN is corrected.",
            details={"reason": "service_order_vin_correction_ready_for_billing", "orderNumbers": ready},
        )
    return [*car.named, *(row for row in car.others if row.id in follows)]


def _follows(
    order: ServiceOrder, car: _Car, *, also: Collection[uuid.UUID] | None, shown: Collection[uuid.UUID] | None
) -> set[uuid.UUID]:
    """The further orders that follow; 409 when the desk saw another list (ADR-242 T22)."""

    listed = {row.id for row in [*car.named, *car.others]} - {order.id}
    if shown is not None and set(shown) - {order.id} != listed:
        raise _orders_changed()
    if also is None:
        return car.proposed
    if not set(also) - {order.id} <= listed:
        raise _orders_changed()
    follows = [row for row in car.others if row.id in set(also)]
    split = _configurations(follows) & _configurations(row for row in car.others if row.id not in set(also))
    if split:
        numbers = sorted(row.order_number for row in car.others if row.vehicle_configuration_id in split)
        raise ConflictError(
            f"{', '.join(numbers)} name one car: they follow together or not at all.",
            details={"reason": "service_order_vin_correction_orders_together", "orderNumbers": numbers},
        )
    return {row.id for row in follows}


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
    # KAN-938: one entry or correction per car at a time, Vehicle's half included (`lock_vin_entry`) —
    # for every configuration of the orders shown, in id order.
    listed = _car(db, order)
    entries = _configurations([*listed.named, *listed.others])
    db.rollback()
    _lock_entries(db, entries)
    order = orders.get_order_or_404(db, tenant_id=tenant_id, order_id=order_id)
    if _refuse(order) != configuration_id:
        raise _orders_changed()
    check_version(order.version, expected_version, entity_name="Service order")
    # Judged before Vehicle writes anything, and again under every lock.
    moving = _orders_that_move(order, _car(db, order), also=also_order_ids, shown=shown_order_ids)
    configuration_ids = _configurations(moving)
    if not configuration_ids <= entries:
        raise _orders_changed()
    wrong_id = order.vehicle_id
    assert wrong_id is not None  # `_refuse`

    corrected: list[ConfigurationVinCorrected] = []
    try:
        for each in [configuration_id, *sorted(configuration_ids - {configuration_id})]:
            corrected.append(
                correct_record_configuration_vin(
                    db,
                    tenant_id=tenant_id,
                    configuration_id=each,
                    from_vehicle_id=wrong_id,
                    new_vin=new_vin,
                    reason=reason,
                    actor_id=actor_id,
                )
            )
        order = _follow(
            db,
            tenant_id=tenant_id,
            order_id=order_id,
            expected_version=expected_version,
            configuration_id=configuration_id,
            configuration_ids=configuration_ids,
            wrong_id=wrong_id,
            vehicle_id=corrected[0].vehicle_id,
            reason=reason,
            also_order_ids=also_order_ids,
            shown_order_ids=shown_order_ids,
            actor_id=actor_id,
        )
        db.commit()
    except BaseException:
        db.rollback()
        _take_back(db, tenant_id=tenant_id, corrected=corrected, actor_id=actor_id)
        raise
    db.refresh(order)
    return order


def _lock_entries(db: Session, configuration_ids: Iterable[uuid.UUID]) -> None:
    for configuration_id in sorted(configuration_ids):
        lock_vin_entry(db, configuration_id)


def _take_back(
    db: Session, *, tenant_id: uuid.UUID, corrected: Iterable[ConfigurationVinCorrected], actor_id: uuid.UUID
) -> None:
    """The compensation, for each configuration Vehicle's half reached. Judged on its orders as they stand
    now (they always move together), under the entry's lock: a commit that landed although its answer was
    lost, or another desk that finished the correction since the rollback let the lock go, leaves them on
    the corrected record — then Vehicle's half is right. One that cannot be taken back does not keep the
    others from it; the error that led here is the one to report, the nightly reconciliation the rest."""

    for each in sorted(corrected, key=lambda one: one.configuration_id):
        try:
            lock_vin_entry(db, each.configuration_id)
            named = db.scalar(
                select(ServiceOrder.vehicle_id)
                .where(
                    ServiceOrder.tenant_id == tenant_id,
                    ServiceOrder.vehicle_configuration_id == each.configuration_id,
                    ServiceOrder.vehicle_id.is_not(None),
                )
                .limit(1)
            )
            if named is None or resolve_merged_vehicle_id(db, named) != resolve_merged_vehicle_id(db, each.vehicle_id):
                revert_record_configuration_vin_correction(
                    db, tenant_id=tenant_id, corrected=each, reason=_TAKEN_BACK, actor_id=actor_id
                )
        except Exception:
            logger.exception(
                "KAN-935: the corrected VIN of configuration %s could not be taken back", each.configuration_id
            )
            db.rollback()  # a failed read leaves the session unusable for the next one
    db.rollback()  # lets the locks go; nothing was written here


def _lock_both_cars(
    db: Session, *, configuration_ids: set[uuid.UUID], wrong_id: uuid.UUID, vehicle_id: uuid.UUID
) -> uuid.UUID:
    """The configurations' locks, then both records' merge locks, each in id order (ADR-237 (2)); a
    corrected record merged meanwhile is followed, as `vin_arrival._lock_cars` does. A wrong one merged
    meanwhile is seen on the order: the merge's consumer moved it, so its version did too."""

    for attempt in range(3):
        if attempt:
            _lock_entries(db, configuration_ids)
        for configuration_id in sorted(configuration_ids):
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
    configuration_ids: set[uuid.UUID],
    wrong_id: uuid.UUID,
    vehicle_id: uuid.UUID,
    reason: str,
    also_order_ids: Collection[uuid.UUID] | None,
    shown_order_ids: Collection[uuid.UUID] | None,
    actor_id: uuid.UUID,
) -> ServiceOrder:
    """Aftersales' half under its locks. Flushes only; `correct_vin` commits."""

    vehicle_id = _lock_both_cars(db, configuration_ids=configuration_ids, wrong_id=wrong_id, vehicle_id=vehicle_id)
    for each in sorted(configuration_ids):
        orders.lock_stay_car(db, tenant_id=tenant_id, car=orders.CarRef(configuration_id=each))
    for car_id in sorted({wrong_id, vehicle_id}):
        orders.lock_stay_car(db, tenant_id=tenant_id, car=orders.CarRef(vehicle_id=car_id))
    db.expire_all()  # what was read before the waits is judged again, afresh
    locked = list(
        db.scalars(
            select(ServiceOrder)
            .where(
                ServiceOrder.tenant_id == tenant_id,
                or_(
                    ServiceOrder.vehicle_configuration_id == configuration_id,
                    ServiceOrder.vehicle_id == wrong_id,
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
    moving = _orders_that_move(order, car, also=also_order_ids, shown=shown_order_ids)
    if _configurations(moving) != configuration_ids:
        raise _orders_changed()  # Vehicle's half was done for another list of the car's orders
    moving_ids = {row.id for row in moving}

    summary = get_vehicle_summaries(db, [vehicle_id]).get(vehicle_id)
    label = orders.vehicle_label(summary) if summary is not None else order.vehicle_label
    left = _move_stays(db, car=car, moving=moving, vehicle_id=vehicle_id, wrong_id=wrong_id, label=label)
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
    db: Session, *, car: _Car, moving: list[ServiceOrder], vehicle_id: uuid.UUID, wrong_id: uuid.UUID, label: str
) -> dict[uuid.UUID, uuid.UUID]:
    """This car's stays name the corrected record (module docstring). Flushes only; returns, for each
    order told apart, the running stay it left."""

    tenant_id, moving_ids = moving[0].tenant_id, {row.id for row in moving}
    this_cars = _this_cars(moving, stays=car.stays, arrivals=car.arrivals)
    left: dict[uuid.UUID, uuid.UUID] = {}
    kept = db.scalar(
        select(ServiceStay)
        .where(
            ServiceStay.tenant_id == tenant_id,
            ServiceStay.vehicle_id == vehicle_id,
            ServiceStay.departed_at.is_(None),
        )
        .with_for_update()
    )
    ended = _arrivals_ended_in_another_stay(
        db, car=car, this_cars=this_cars, moving=moving, vehicle_id=vehicle_id, label=label
    )
    for stay in ended:
        _publish_stay(db, stay, vehicle_id=vehicle_id, corrected_from=wrong_id)
    assert car.running is not None  # `_orders_that_move`
    if car.running.id not in this_cars:
        links = [link for link in _links(db, car.running.id) if link.service_order_id in moving_ids]
        target = kept or (ended[-1] if ended else None)
        if target is not None and kept is None:
            db.add(target)
            db.flush()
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
            ServiceStay.id.in_({stay.id for stay in car.stays} & this_cars),
            ServiceStay.vehicle_id.is_distinct_from(vehicle_id),
        )
        .order_by(ServiceStay.id)
        .with_for_update()
    ).all()
    for stay in own_stays:
        # A past visit keeps every order it was handed over with, the other car's too: that happened.
        if stay.departed_at is None:
            for link in _links(db, stay.id):
                if link.service_order_id not in moving_ids:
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


def _arrivals_ended_in_another_stay(
    db: Session,
    *,
    car: _Car,
    this_cars: set[uuid.UUID],
    moving: list[ServiceOrder],
    vehicle_id: uuid.UUID,
    label: str,
) -> list[ServiceStay]:
    """The stays this car's own arrivals began, which an entry ended in another running stay of the wrong
    record (`_end_stay_in`): each as the history recorded it and under its own id — its mileage is known
    by it —, the newest last. Not added."""

    began = {stay_id: car.arrivals[stay_id] for stay_id in this_cars & car.arrivals.keys()}
    known = set(db.scalars(select(ServiceStay.id).where(ServiceStay.id.in_(began))))
    ended = []
    for stay_id, arrival in sorted(began.items(), key=lambda item: (item[1].event.created_at, item[0])):
        if stay_id in known:
            continue
        received = next(row for row in moving if row.id in arrival.received_on)
        after, by = arrival.event.after or {}, arrival.event.actor_id
        ended.append(
            ServiceStay(
                id=stay_id,
                tenant_id=received.tenant_id,
                vehicle_id=vehicle_id,
                vehicle_configuration_id=received.vehicle_configuration_id,
                vehicle_label=label,
                vehicle_label_refreshed_at=utcnow(),
                location_id=received.location_id,
                location_label=received.location_label,
                location_label_refreshed_at=received.location_label_refreshed_at,
                parking_place=after.get("parkingPlace"),
                key_tag=after.get("keyTag"),
                arrived_at=arrival.event.created_at,
                arrived_by=by,
                arrival_channel=ArrivalChannel(after.get("channel", ArrivalChannel.DESK)),
                arrival_mileage=after["mileage"],
                previous_mileage=current_mileage(db, vehicle_id),
                arrival_remark=after.get("remark"),
                created_by=by,
                updated_by=by,
            )
        )
    return ended


# --- what the dialog shows --------------------------------------------------------------------------


@dataclasses.dataclass(frozen=True)
class CorrectionOrder:
    """Another order of the car or of its stays, as «VIN korrigieren» lists it (plain values)."""

    id: uuid.UUID
    order_number: str
    state: ServiceOrderState
    contact_label: str
    order_date: dt.date
    # The orders naming one configuration follow together or not at all.
    vehicle_configuration_id: uuid.UUID | None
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
                vehicle_configuration_id=row.vehicle_configuration_id,
                always_follows=row.id in named_ids,
                proposed=row.id in named_ids or row.id in car.proposed,
            )
            for row in sorted([*car.named, *car.others], key=lambda row: row.order_number)
            if row.id != order.id
        ],
    )
