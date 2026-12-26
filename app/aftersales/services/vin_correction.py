"""«VIN korrigieren» on the workshop order (KAN-935, ruling 234; ADR-242, model: KAN-353/557 in Stock).

A VIN typed wrong with «VIN eintragen» or «Fahrzeug ist da» (`vin_arrival.py`) puts the car's orders,
stays, planner bookings and mileages on another car's record. The role aftersales and the dealer
manager correct it with a reason, **while the car is in the house and nothing on its orders is ready
for billing**. In two halves (ADR-047, rule 12), like the entry:

1. **Vehicle's half** (`vehicle.public.correct_record_configuration_vin`, its own sessions): each
   configuration that moves takes the corrected VIN and that car's record, compare-and-set on the wrong one.
2. **Aftersales' half** (`_follow`), one transaction under ADR-237's lock order: the orders and the
   stays name the corrected record. If a part of either half fails, `_take_back` puts every configuration back.

**Whose the orders and the arrivals are** is `vin_correction_car.py`'s: the one rule, what the desk is
shown and what is proposed. The desk confirms (`also_order_ids`, None = as proposed). An order with a
configuration of its own brings every order naming it, and has that configuration corrected with it:
order and configuration never name two cars. An order that does not follow keeps the record it names.

**«Rechnungsbereit» stops it** (ruling 234) on every order that follows, on every order of the running
stay, and on one opened since the entry for this car that a visit received for it held. An older order
of such a visit that named the record from the start is the other car's: it is not shown and stays as
it was handed over.

**The stays** (`_move_stays`). This car's own go with both their mileages: a past one is re-keyed, the
running one too, or it joins a running stay the corrected record has here (check 23). The running stay
stays with the car it was received for, and the orders of the other one leave it. If an entry had ended
that car's own arrival in it, it is here again under it, as the history recorded it — this car or the
one that keeps the record alike —, unless it left the house since.

Facts, in the same transaction: `aftersales.service_order.vehicle_identified` per order that followed
(`fromCarId`, `formerCarIds`: Planning moves its bookings) and `aftersales.service_stay.vehicle_identified`
per stay (`correctedFromVehicleId`: Vehicle moves its mileages).
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Collection, Iterable, Sequence

from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from app.aftersales.models.service_order import ServiceOrder, ServiceOrderState
from app.aftersales.models.service_stay import ArrivalChannel, ServiceOrderStay, ServiceStay
from app.aftersales.services import service_order as orders
from app.aftersales.services.car_names import CarName, name_of_recorded_car
from app.aftersales.services.vin_arrival import (
    VEHICLE_IDENTIFIED_EVENT,
    _end_stay_in,
    _hold_in_running_stay,
    _orders_changed,
    _publish_stay,
    lock_vin_entry,
)
from app.aftersales.services.vin_correction_car import (
    CORRECTED_ACTION,
    Car,
    configurations,
    order_history,
    own_arrivals,
    read_car,
)
from app.core.audit_model import AuditEvent
from app.core.base import utcnow
from app.core.concurrency import check_version
from app.core.errors import AppError, ConflictError
from app.vehicle.public import (
    ConfigurationVinCorrected,
    correct_record_configuration_vin,
    current_mileage,
    resolve_merged_vehicle_id,
    revert_record_configuration_vin_correction,
)

logger = logging.getLogger(__name__)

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


def _orders_that_move(
    order: ServiceOrder, car: Car, *, also: Collection[uuid.UUID] | None, shown: Collection[uuid.UUID] | None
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
    order: ServiceOrder, car: Car, *, also: Collection[uuid.UUID] | None, shown: Collection[uuid.UUID] | None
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
    split = configurations(follows) & configurations(row for row in car.others if row.id not in set(also))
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
    listed = read_car(db, order)
    entries = configurations([*listed.named, *listed.others])
    db.rollback()
    _lock_entries(db, entries)
    order = orders.get_order_or_404(db, tenant_id=tenant_id, order_id=order_id)
    if _refuse(order) != configuration_id:
        raise _orders_changed()
    check_version(order.version, expected_version, entity_name="Service order")
    # Judged before Vehicle writes anything, and again under every lock.
    moving = _orders_that_move(order, read_car(db, order), also=also_order_ids, shown=shown_order_ids)
    configuration_ids = configurations(moving)
    if not configuration_ids <= entries:
        raise _orders_changed()
    wrong_id = order.vehicle_id
    assert wrong_id is not None  # `_refuse`

    corrected: list[ConfigurationVinCorrected] = []
    try:
        _correct_configurations(
            db, corrected, tenant_id=tenant_id, configuration_id=configuration_id, moving=moving, wrong_id=wrong_id,
            new_vin=new_vin, reason=reason, actor_id=actor_id,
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


def _correct_configurations(
    db: Session,
    corrected: list[ConfigurationVinCorrected],
    *,
    tenant_id: uuid.UUID,
    configuration_id: uuid.UUID,
    moving: Iterable[ServiceOrder],
    wrong_id: uuid.UUID,
    new_vin: str,
    reason: str,
    actor_id: uuid.UUID,
) -> None:
    """Vehicle's half, the order's own configuration first; `corrected` takes each as it is written, for
    the compensation. A refusal on a further one names the orders of its car: the dialog is open on
    another order, and the desk can leave those out."""

    numbers: dict[uuid.UUID, list[str]] = {}
    for row in sorted(moving, key=lambda row: row.order_number):
        if row.vehicle_configuration_id is not None:
            numbers.setdefault(row.vehicle_configuration_id, []).append(row.order_number)
    for each in [configuration_id, *sorted(numbers.keys() - {configuration_id})]:
        try:
            done = correct_record_configuration_vin(
                db, tenant_id=tenant_id, configuration_id=each, from_vehicle_id=wrong_id, new_vin=new_vin,
                reason=reason, actor_id=actor_id,
            )
        except AppError as refused:
            if each != configuration_id:
                refused.message = f"{refused.message} It is about the car of {', '.join(numbers[each])}."
                refused.details = {**(refused.details or {}), "carOfOrderNumbers": numbers[each]}
            raise
        corrected.append(done)
        if len({resolve_merged_vehicle_id(db, one.vehicle_id) for one in (corrected[0], done)}) > 1:
            # A pre-1981 chassis number names a car only together with its make (KAN-535).
            raise ConflictError(
                f"With the make entered on {', '.join(numbers[each])}, {done.vin} is another car: "
                "align the make, or leave the order out.",
                details={"reason": "service_order_vin_correction_other_make", "orderNumbers": numbers[each]},
            )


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
    car = read_car(db, order)
    moving = _orders_that_move(order, car, also=also_order_ids, shown=shown_order_ids)
    if configurations(moving) != configuration_ids:
        raise _orders_changed()  # Vehicle's half was done for another list of the car's orders
    moving_ids = {row.id for row in moving}

    left, theirs = _move_stays(
        db, car=car, moving=moving, vehicle_id=vehicle_id, wrong_id=wrong_id, actor_id=actor_id
    )
    on_this_order = {"vinCorrectedOn": order.order_number}
    now = utcnow()
    for row in moving:
        before, left_car_id, history = orders.snapshot(row), orders.planner_car_id(row), order_history(db, row)
        name = _name(db, row, vehicle_id)
        row.vehicle_id = vehicle_id
        if name is not None:
            row.vehicle_label, row.vehicle_vin, row.vehicle_label_refreshed_at = name.label, name.vin, now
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
            # The other car's: it keeps its record, and is in the house if that car came by itself.
            orders.record_order_change(
                db,
                row,
                action="service_order_left_stay",
                actor_id=actor_id,
                before={"stayId": str(left[row.id])},
                after={
                    "toldApartFrom": order.order_number,
                    **({"stayId": str(theirs.id)} if theirs is not None else {}),
                    **on_this_order,
                },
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


def _name(db: Session, row: ServiceOrder | ServiceStay, vehicle_id: uuid.UUID) -> CarName | None:
    """What the row is called once it names this record (KAN-942, ADR-441): its plate in the register,
    make and model; the VIN is kept beside it on an order."""

    return name_of_recorded_car(
        db, tenant_id=row.tenant_id, vehicle_id=vehicle_id, configuration_id=row.vehicle_configuration_id
    )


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
    car: Car,
    moving: list[ServiceOrder],
    vehicle_id: uuid.UUID,
    wrong_id: uuid.UUID,
    actor_id: uuid.UUID,
) -> tuple[dict[uuid.UUID, uuid.UUID], ServiceStay | None]:
    """The two cars' stays are told apart (module docstring). Flushes only; returns the running stay each
    order of the other car left, and the one that car has here again."""

    tenant_id, moving_ids = moving[0].tenant_id, {row.id for row in moving}
    own = own_arrivals(car.arrivals, moving)
    kept = db.scalar(
        select(ServiceStay)
        .where(
            ServiceStay.tenant_id == tenant_id,
            ServiceStay.vehicle_id == vehicle_id,
            ServiceStay.departed_at.is_(None),
        )
        .with_for_update()
    )
    ended = _ended_arrivals(db, car=car, rows=moving, vehicle_id=vehicle_id)
    for stay in ended:
        _publish_stay(db, stay, vehicle_id=vehicle_id, corrected_from=wrong_id)
    assert car.running is not None  # `_orders_that_move`
    if car.running.id not in own:
        links = [link for link in _links(db, car.running.id) if link.service_order_id in moving_ids]
        target = kept or _here_again(db, car=car, ended=ended)
        if target is not None and kept is None:
            target.previous_mileage = current_mileage(db, vehicle_id)
        held = {link.service_order_id for link in _links(db, kept.id)} if kept is not None else set()
        for link in links:
            if target is None or link.service_order_id in held:
                db.delete(link)
            else:
                link.stay_id = target.id
        db.flush()

    left: dict[uuid.UUID, uuid.UUID] = {}
    own_stays = db.scalars(
        select(ServiceStay)
        .where(
            ServiceStay.id.in_({stay.id for stay in car.stays} & own.keys()),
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
        name = _name(db, stay, vehicle_id)
        stay.vehicle_id = vehicle_id
        if name is not None:
            stay.vehicle_label, stay.vehicle_label_refreshed_at = name.label, utcnow()
        if stay.departed_at is None:
            stay.previous_mileage = current_mileage(db, vehicle_id)
        db.flush()
    return left, _other_car_here_again(db, car=car, left=left, wrong_id=wrong_id, actor_id=actor_id)


def _other_car_here_again(
    db: Session, *, car: Car, left: Collection[uuid.UUID], wrong_id: uuid.UUID, actor_id: uuid.UUID
) -> ServiceStay | None:
    """The orders told apart are held by their own car's arrival again, if an entry had ended it in the
    running stay they left. Its mileage is on that car's record already."""

    apart = [row for row in car.others if row.id in left]
    if not apart:
        return None
    ended = _ended_arrivals(db, car=car, rows=apart, vehicle_id=wrong_id)
    theirs = _here_again(db, car=car, ended=ended)
    if theirs is None:
        return None
    for row in apart:
        db.add(
            ServiceOrderStay(
                tenant_id=row.tenant_id, service_order_id=row.id, stay_id=theirs.id, joined_at=utcnow(),
                created_by=actor_id, updated_by=actor_id,
            )
        )
    db.flush()
    return theirs


def _here_again(db: Session, *, car: Car, ended: Sequence[ServiceStay]) -> ServiceStay | None:
    """The newest of a car's own arrivals that were ended in another stay is its running stay again —
    none when the car has left since, with that other stay."""

    still_here = [stay for stay in ended if not car.arrivals[stay.id].left_since]
    if not still_here:
        return None
    db.add(still_here[-1])
    db.flush()
    return still_here[-1]


def _ended_arrivals(
    db: Session, *, car: Car, rows: list[ServiceOrder], vehicle_id: uuid.UUID
) -> list[ServiceStay]:
    """The stays the arrivals of the car whose orders are `rows` began, which an entry ended in another
    running stay of the wrong record (`_end_stay_in`): each as the history recorded it and under its own
    id — its mileage is known by it —, the newest last. Not added."""

    began = own_arrivals(car.arrivals, rows)
    known = set(db.scalars(select(ServiceStay.id).where(ServiceStay.id.in_(began))))
    gone = {stay_id: arrival.event for stay_id, arrival in began.items() if arrival.event and stay_id not in known}
    ended = []
    for stay_id, event in sorted(gone.items(), key=lambda item: (item[1].created_at, item[0])):
        received = next(row for row in rows if row.id in began[stay_id].received_for)
        name = _name(db, received, vehicle_id)
        after, by = event.after or {}, event.actor_id
        ended.append(
            ServiceStay(
                id=stay_id,
                tenant_id=received.tenant_id,
                vehicle_id=vehicle_id,
                vehicle_configuration_id=received.vehicle_configuration_id,
                vehicle_label=name.label if name is not None else received.vehicle_label,
                vehicle_label_refreshed_at=utcnow(),
                location_id=received.location_id,
                location_label=received.location_label,
                location_label_refreshed_at=received.location_label_refreshed_at,
                parking_place=after.get("parkingPlace"),
                key_tag=after.get("keyTag"),
                arrived_at=event.created_at,
                arrived_by=by,
                arrival_channel=ArrivalChannel(after.get("channel", ArrivalChannel.DESK)),
                arrival_mileage=after["mileage"],
                previous_mileage=after.get("previousMileage"),
                arrival_remark=after.get("remark"),
                created_by=by,
                updated_by=by,
            )
        )
    return ended
