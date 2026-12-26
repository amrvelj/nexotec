"""The VIN arrives (KAN-862; ADR-242 (4), criterion 3 and 4; rulings 36, 185).

An order for a car before its VIN names the configuration in mode `record` that «find the car»
made. When the VIN is entered — on the order's overview or with «Fahrzeug ist da» — it is one
Aftersales service function, `enter_vin`, in two halves (ADR-047, rule 12):

1. **Vehicle's half**, on Vehicle's own sessions: `vehicle.public.assign_vin_to_record_configuration`
   normalises the VIN (a pre-1981 car's chassis number too, Anto 2026-12-03), finds or creates the
   car's record, links the configuration to it and records the car's plate in the group's register
   (KAN-942). It is idempotent: a retry writes nothing and
   answers the same record, so no compensation is needed — a second half that failed is simply
   run again. The plate it moved stays moved, on purpose (ADR-441): the desk said which car
   carries it, and that holds whatever became of the order. Entered again, the VIN finds the plate
   on its record and asks nothing.
2. **Aftersales' half**, one transaction: the order, and the other orders of this Betrieb naming
   that configuration and no record **that the desk confirmed** (Anto, 2026-12-03: «the desk sees
   and confirms»; `also_order_ids`, None = all), take the record (`vehicle_id`; the configuration
   id stays, the car's history). The stays of those orders follow; a running one meets a running
   stay the record already has here (the same car, received through another order): the two
   become one, as a vehicle merge makes them (KAN-860's rule; check 23). Then every open order of
   the car is held by its running stay, if it has one (decision 61).

**An order the desk unticked is another car** (a wrong «Dieses Fahrzeug übernehmen», a plate on two
cars): it keeps the configuration, without the VIN, and stays «VIN fehlt» until its own VIN is
entered; it leaves a stay of this car. So the configuration that takes the VIN is then a copy
(`vehicle.public.copy_configuration_for_host`, Vehicle's own session; discarded again if this half
fails), and the confirmed orders and their stays name the copy (ADR-242 T16).

Locks, in ADR-237's order: the configurations' locks and the record's merge lock (the record a
merge left alive, followed), then the stay locks, then every order of the car — those naming the
configuration and the record's open ones — in id order, read afresh. The order's If-Match is
judged after them.

Facts, in the same transaction (the outbox):
- `aftersales.service_order.vehicle_identified`, one per order that took the record (the order's
  payload shape): Planning moves the order's bookings to the record (ADR-242 T3).
- `aftersales.service_order.configuration_attached` for an order that took the copy (KAN-270:
  Vehicle stamps it taken).
- `aftersales.service_stay.vehicle_identified`, one per stay that followed (the stay's payload
  shape): Vehicle records the arrival's mileage — and a departure's, when the car already left —
  on the record, each with its own day (criterion 4).
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import logging
import uuid
from collections.abc import Collection

from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from app.aftersales.models.order_planning import NoShowEnd
from app.aftersales.models.service_order import ServiceOrder, ServiceOrderState
from app.aftersales.models.service_stay import ServiceOrderStay, ServiceStay
from app.aftersales.services import no_shows, stays
from app.aftersales.services import service_order as orders
from app.aftersales.services.car_names import CarName, RecordedCar, names_of_recorded_cars
from app.core.base import utcnow
from app.core.concurrency import check_version
from app.core.errors import ConflictError
from app.core.outbox import OutboxEvent, publish
from app.core.own_session import own_session
from app.core.validators import normalise_vin
from app.vehicle.public import (
    PlateAnswer,
    assign_vin_to_record_configuration,
    copy_configuration_for_host,
    discard_configuration_copy,
    find_record_for_configuration_vin,
    get_configuration_for_host,
    get_vehicle_summaries,
    resolve_merged_vehicle_id,
)

logger = logging.getLogger(__name__)

VEHICLE_IDENTIFIED_EVENT = "aftersales.service_order.vehicle_identified"
STAY_VEHICLE_IDENTIFIED_EVENT = "aftersales.service_stay.vehicle_identified"


def _vin_present(order: ServiceOrder) -> ConflictError:
    return ConflictError(
        f"The car on service order {order.order_number} already has its VIN.",
        details={"reason": "service_order_vin_present"},
    )


def _orders_changed() -> ConflictError:
    return ConflictError(
        "The orders of this car changed while the VIN was being entered — reload them and try again.",
        details={"reason": "service_order_vin_orders_changed"},
    )


def _refuse(order: ServiceOrder) -> uuid.UUID:
    orders.refuse_frozen(order)
    if order.vehicle_id is not None or order.vehicle_configuration_id is None:
        raise _vin_present(order)
    return order.vehicle_configuration_id


def _before_vin(db: Session, *, tenant_id: uuid.UUID, configuration_id: uuid.UUID, lock: bool = False):
    query = select(ServiceOrder).where(
        ServiceOrder.tenant_id == tenant_id,
        ServiceOrder.vehicle_configuration_id == configuration_id,
        ServiceOrder.vehicle_id.is_(None),
    )
    if lock:
        query = query.order_by(ServiceOrder.id).with_for_update().execution_options(populate_existing=True)
    return list(db.scalars(query))


def _split(
    order_id: uuid.UUID,
    candidates: Collection[uuid.UUID],
    also: Collection[uuid.UUID] | None,
    shown: Collection[uuid.UUID] | None = None,
):
    """The other orders of the car that follow and those told apart. An id the desk confirmed that
    is no longer another order of this car before its VIN: 409, the desk saw another list. With
    `shown` (the list the screen showed, ADR-242 T22), any difference is 409: an order created
    meanwhile is never told apart, or followed, unseen."""

    others = set(candidates) - {order_id}
    if shown is not None and set(shown) - {order_id} != others:
        raise _orders_changed()
    if also is None:
        return others, set()
    confirmed = set(also) - {order_id}
    if not confirmed <= others:
        raise _orders_changed()
    return confirmed, others - confirmed


def enter_vin(
    db: Session,
    *,
    tenant_id: uuid.UUID,
    group_id: uuid.UUID,
    order_id: uuid.UUID,
    expected_version: int,
    vin: str,
    actor_id: uuid.UUID,
    also_order_ids: Collection[uuid.UUID] | None = None,
    shown_order_ids: Collection[uuid.UUID] | None = None,
    plate_answer: PlateAnswer | None = None,
) -> ServiceOrder:
    """Criterion 3: the order's car gets its VIN, finds or creates its record, and the orders and
    stays of that car (this Betrieb) the desk confirmed point to it from now on. Its plate enters
    the group's register with the record (KAN-942): 409 `plate_current_on_other_vehicle` before
    anything is written, until `plate_answer` settles it. Commits."""

    order = orders.get_order_or_404(db, tenant_id=tenant_id, order_id=order_id)
    configuration_id = _refuse(order)
    # KAN-938: one entry per car at a time, from here to the commit — Vehicle's half included, which
    # runs on Vehicle's own sessions and takes none of Aftersales' locks. Another desk's VIN on this car
    # therefore lands either wholly before this entry reads the car (and is seen: refused below or in
    # `_follow`) or wholly after it commits; never between the under-lock check and the commit.
    db.rollback()
    lock_vin_entry(db, configuration_id)
    order = orders.get_order_or_404(db, tenant_id=tenant_id, order_id=order_id)
    if _refuse(order) != configuration_id:
        raise _orders_changed()
    check_version(order.version, expected_version, entity_name="Service order")
    candidates = [row.id for row in _before_vin(db, tenant_id=tenant_id, configuration_id=configuration_id)]
    _follows, apart = _split(order.id, candidates, also_order_ids, shown_order_ids)
    if apart and get_configuration_for_host(db, tenant_id=tenant_id, configuration_id=configuration_id).vin:
        # An earlier entry wrote the VIN and did not finish (reconciliation reports it): every order
        # naming the configuration is that car's now; the entry is finished with all of them.
        raise ConflictError(
            "The VIN of this car was entered before and the change did not finish: enter it again with every "
            "order of the car.",
            details={"reason": "service_order_vin_entry_unfinished"},
        )
    # Nothing but the entry's advisory lock is held while Vehicle works on its own sessions: the reads
    # above lock no row, and no Vehicle path takes this lock.

    # An order told apart keeps the configuration; the car the VIN names takes a copy (ADR-242 T16).
    copy_id = None
    if apart:
        with own_session(db) as own:  # Vehicle commits it on a session of its own (ADR-047), as Sales' copy
            copy_id = copy_configuration_for_host(
                own, tenant_id=tenant_id, configuration_id=configuration_id, actor_id=actor_id
            ).id
    try:
        # 1. Vehicle's half: the record, found or created; the configuration linked to it.
        assigned = assign_vin_to_record_configuration(
            db,
            tenant_id=tenant_id,
            group_id=group_id,
            configuration_id=copy_id or configuration_id,
            vin=vin,
            actor_id=actor_id,
            plate_answer=plate_answer,
        )
        # 2. Aftersales' half, flushed, not yet committed.
        order = _follow(
            db,
            tenant_id=tenant_id,
            order_id=order_id,
            expected_version=expected_version,
            configuration_id=configuration_id,
            copy_id=copy_id,
            vehicle_id=assigned.vehicle_id,
            also_order_ids=also_order_ids,
            shown_order_ids=shown_order_ids,
            actor_id=actor_id,
        )
    except BaseException:
        db.rollback()
        if copy_id is not None:
            try:
                with own_session(db) as own:
                    discard_configuration_copy(own, tenant_id=tenant_id, configuration_id=copy_id, actor_id=actor_id)
            except Exception:  # the original error is the one to report; the copy is held by nobody
                logger.exception("KAN-862: the configuration copy %s could not be discarded", copy_id)
        raise
    # Outside the compensation on purpose: once the commit may have landed, the orders and stays may
    # name the copy, so it is never discarded from here on. A commit that truly failed leaves the copy
    # held by nobody but carrying the VIN and linked to the record: the daily purge counts it as held
    # (a configuration linked to a record) and keeps it, and an entry again makes a second copy.
    # KAN-938 decided not to report it: Vehicle cannot tell it from a configuration a user identified
    # and kept without a host (VIN, record, no host), and it holds nothing the record does not.
    db.commit()
    db.refresh(order)
    return order


def lock_vin_entry(db: Session, configuration_id: uuid.UUID) -> None:
    """KAN-938: «VIN eintragen» on a car before its VIN, serialised per configuration (the car the
    orders name before the entry) for the whole entry. The first lock an entry takes; taken by nothing
    else, so it never waits behind a lock an entry holds."""

    orders.advisory_lock(db, f"aftersales.vin_entry:{configuration_id}")


def _lock_cars(
    db: Session, *, entry_configuration_id: uuid.UUID, configuration_ids: set[uuid.UUID], vehicle_id: uuid.UUID
) -> uuid.UUID:
    """The configurations' locks and the record's merge lock; a record merged meanwhile is
    followed to the one alive (KAN-837's consumer moves the orders under the same lock). A retry
    lets every lock go, so it takes the entry's lock (KAN-938) first again."""

    for attempt in range(3):
        if attempt:
            lock_vin_entry(db, entry_configuration_id)
        for configuration_id in sorted(configuration_ids):
            orders.lock_order_configuration(db, configuration_id)
        orders.lock_order_vehicle(db, vehicle_id)
        alive = resolve_merged_vehicle_id(db, vehicle_id)
        if alive == vehicle_id:
            return vehicle_id
        db.rollback()  # never wait on a second merge lock while holding the first
        vehicle_id = alive
    raise ConflictError(
        "The car's record changed while the VIN was being entered — try again.",
        details={"reason": "service_order_car_changed"},
    )


def _follow(
    db: Session,
    *,
    tenant_id: uuid.UUID,
    order_id: uuid.UUID,
    expected_version: int,
    configuration_id: uuid.UUID,
    copy_id: uuid.UUID | None,
    vehicle_id: uuid.UUID,
    also_order_ids: Collection[uuid.UUID] | None,
    shown_order_ids: Collection[uuid.UUID] | None,
    actor_id: uuid.UUID,
) -> ServiceOrder:
    """Aftersales' half under its locks. Flushes only: `enter_vin` commits, outside the copy's
    compensation."""

    target_id = copy_id or configuration_id
    vehicle_id = _lock_cars(
        db, entry_configuration_id=configuration_id, configuration_ids={configuration_id, target_id}, vehicle_id=vehicle_id
    )
    orders.lock_stay_car(db, tenant_id=tenant_id, car=orders.CarRef(configuration_id=configuration_id))
    if copy_id is not None:
        orders.lock_stay_car(db, tenant_id=tenant_id, car=orders.CarRef(configuration_id=copy_id))
    orders.lock_stay_car(db, tenant_id=tenant_id, car=orders.CarRef(vehicle_id=vehicle_id))

    # Every order of the car, read afresh in id order: those before the VIN and the record's open ones.
    locked = list(
        db.scalars(
            select(ServiceOrder)
            .where(
                ServiceOrder.tenant_id == tenant_id,
                or_(
                    ServiceOrder.id == order_id,
                    and_(ServiceOrder.vehicle_configuration_id == configuration_id, ServiceOrder.vehicle_id.is_(None)),
                    and_(ServiceOrder.vehicle_id == vehicle_id, ServiceOrder.state.in_(orders.OPEN_STATES)),
                ),
            )
            .order_by(ServiceOrder.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    )
    order = next((row for row in locked if row.id == order_id), None)
    if order is None:
        order = orders.get_order_or_404(db, tenant_id=tenant_id, order_id=order_id)  # 404 for another Betrieb
    if order.vehicle_id is not None:
        # Another desk entered it first (the same VIN reached the same record): nothing to do here.
        raise _vin_present(order)
    if order.vehicle_configuration_id != configuration_id:
        raise _orders_changed()
    check_version(order.version, expected_version, entity_name="Service order")
    before_vin = [row for row in locked if row.vehicle_id is None and row.vehicle_configuration_id == configuration_id]
    follows, apart = _split(order.id, [row.id for row in before_vin], also_order_ids, shown_order_ids)
    if bool(apart) != (copy_id is not None):
        raise _orders_changed()  # the copy was decided on another list of the car's orders
    if (
        copy_id is not None
        and get_configuration_for_host(db, tenant_id=tenant_id, configuration_id=configuration_id).vin
    ):
        # Another desk entered the VIN on this car meanwhile, all of its orders following: the orders
        # told apart here would keep a configuration carrying that VIN. The desk reloads and sees it.
        raise _orders_changed()
    moving = [row for row in before_vin if row.id == order.id or row.id in follows]
    moving_ids = {row.id for row in moving}

    # KAN-942: named by its plate, which Vehicle's half has just put into the register.
    car = RecordedCar(tenant_id=tenant_id, vehicle_id=vehicle_id, configuration_id=target_id)
    name = names_of_recorded_cars(db, [car]).get(car)
    now = utcnow()

    left = _rekey_stays(
        db,
        tenant_id=tenant_id,
        configuration_id=configuration_id,
        target_id=target_id,
        vehicle_id=vehicle_id,
        name=name,
        moving_ids=moving_ids,
        apart_ids=apart,
    )
    for row in moving:
        before = orders.snapshot(row)
        left_car_id = orders.planner_car_id(row)
        row.vehicle_id = vehicle_id
        row.vehicle_configuration_id = target_id
        if name is not None:
            row.vehicle_label, row.vehicle_vin, row.vehicle_label_refreshed_at = name.label, name.vin, now
        db.flush()
        joined = _hold_in_running_stay(db, row, vehicle_id=vehicle_id, actor_id=actor_id)
        # The history names the other order as data (`vinEnteredOn`), phrased by the screen in its language.
        orders.record_order_change(
            db,
            row,
            action="service_order_vin_entered",
            actor_id=actor_id,
            before=before,
            after={
                **orders.snapshot(row),
                **({"stayId": str(joined)} if joined else {}),
                **({} if row.id == order.id else {"vinEnteredOn": order.order_number}),
            },
        )
        orders.publish_order_fact(db, row, VEHICLE_IDENTIFIED_EVENT, from_car_id=left_car_id)
        if copy_id is not None:
            orders.publish_order_fact(db, row, orders.CONFIGURATION_ATTACHED_EVENT)
    # The record's own open orders not yet held by the stay it has here now (decision 61).
    for row in locked:
        if row.vehicle_id == vehicle_id and row.id not in moving_ids and row.state in orders.OPEN_STATES:
            joined = _hold_in_running_stay(db, row, vehicle_id=vehicle_id, actor_id=actor_id)
            if joined:
                orders.record_order_change(
                    db,
                    row,
                    action="service_order_joined_stay",
                    actor_id=actor_id,
                    after={"stayId": str(joined), "vinEnteredOn": order.order_number},
                )
    for row in before_vin:
        if row.id in left:
            orders.record_order_change(
                db,
                row,
                action="service_order_left_stay",
                actor_id=actor_id,
                before={"stayId": str(left[row.id])},
                after={"toldApartFrom": order.order_number},
            )
    db.flush()
    return order


def _hold_in_running_stay(
    db: Session, row: ServiceOrder, *, vehicle_id: uuid.UUID, actor_id: uuid.UUID
) -> uuid.UUID | None:
    """An open order of a car in the house is held by its running stay (decision 61, check 40): the
    stay's id when the order joins it now, else None. A no-show ends, as with the reception."""

    if row.state not in orders.OPEN_STATES:
        return None
    running = orders.running_stay(db, tenant_id=row.tenant_id, car=orders.CarRef(vehicle_id=vehicle_id))
    if running is None:
        return None
    if db.scalar(
        select(ServiceOrderStay.id).where(
            ServiceOrderStay.stay_id == running.id, ServiceOrderStay.service_order_id == row.id
        )
    ):
        return None
    db.add(
        ServiceOrderStay(
            tenant_id=row.tenant_id,
            service_order_id=row.id,
            stay_id=running.id,
            joined_at=utcnow(),
            created_by=actor_id,
            updated_by=actor_id,
        )
    )
    db.flush()
    no_shows.end_open(db, row, reason=NoShowEnd.RECEPTION, actor_id=actor_id)
    return running.id


def _rekey_stays(
    db: Session,
    *,
    tenant_id: uuid.UUID,
    configuration_id: uuid.UUID,
    target_id: uuid.UUID,
    vehicle_id: uuid.UUID,
    name: CarName | None,
    moving_ids: set[uuid.UUID],
    apart_ids: set[uuid.UUID],
) -> dict[uuid.UUID, uuid.UUID]:
    """The configuration's stays that hold an order taking the record take the record too; one
    holding only orders told apart is the other car's and keeps the configuration. An order told
    apart leaves a stay that follows. A running stay that follows meets the record's running stay
    here, if any: its orders join that stay and it ends as a row (KAN-860's rule, check 23) — its
    arrival's mileage still reaches the record. Flushes only; returns order id -> the stay it left."""

    now = utcnow()
    left: dict[uuid.UUID, uuid.UUID] = {}
    kept = db.scalar(
        select(ServiceStay)
        .where(
            ServiceStay.tenant_id == tenant_id, ServiceStay.vehicle_id == vehicle_id, ServiceStay.departed_at.is_(None)
        )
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
        links = list(db.scalars(select(ServiceOrderStay).where(ServiceOrderStay.stay_id == stay.id)))
        if apart_ids and not any(link.service_order_id in moving_ids for link in links):
            continue  # the other car's stay: it stays with the configuration
        for link in links:
            if link.service_order_id in apart_ids:
                left[link.service_order_id] = stay.id
                db.delete(link)
        db.flush()
        joins = stay.departed_at is None and kept is not None
        if not joins:
            stay.vehicle_id = vehicle_id
            stay.vehicle_configuration_id = target_id
            if name is not None:
                stay.vehicle_label, stay.vehicle_label_refreshed_at = name.label, now
            db.flush()
        # Its readings reach the record either way (the row that joins is never re-keyed: one running
        # stay per car and Betrieb, the partial unique index, holds throughout).
        _publish_stay(db, stay, vehicle_id=vehicle_id)
        if not joins:
            continue
        assert kept is not None
        _end_stay_in(db, stay, kept=kept)
    db.flush()
    return left


def _end_stay_in(db: Session, stay: ServiceStay, *, kept: ServiceStay) -> None:
    """One car in the house twice: the orders of `stay` join `kept`, the record's running stay, and
    `stay` ends as a row (KAN-860's rule, check 23). Flushes only."""

    held = set(db.scalars(select(ServiceOrderStay.service_order_id).where(ServiceOrderStay.stay_id == kept.id)))
    for link in db.scalars(select(ServiceOrderStay).where(ServiceOrderStay.stay_id == stay.id)).all():
        if link.service_order_id in held:
            db.delete(link)
        else:
            link.stay_id = kept.id
    db.flush()
    db.delete(stay)
    db.flush()


def _publish_stay(
    db: Session, stay: ServiceStay, *, vehicle_id: uuid.UUID, corrected_from: uuid.UUID | None = None
) -> None:
    """The stay's car is `vehicle_id` now — before its VIN it had no record, or (KAN-935) its VIN was
    typed for `corrected_from`."""

    payload = stays.stay_payload(stay)
    payload["vehicleId"] = str(vehicle_id)
    payload["correctedFromVehicleId"] = str(corrected_from) if corrected_from else None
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


def enter_vin_on_arrival(
    db: Session,
    *,
    tenant_id: uuid.UUID,
    group_id: uuid.UUID,
    order_id: uuid.UUID,
    expected_version: int,
    vin: str,
    actor_id: uuid.UUID,
    also_order_ids: Collection[uuid.UUID] | None,
    shown_order_ids: Collection[uuid.UUID] | None = None,
    plate_answer: PlateAnswer | None = None,
) -> int | None:
    """«Fahrzeug ist da» with the VIN that came with the car (finding: the two halves are two
    commits). Before anything is written, in the order «VIN eintragen» refuses (frozen, If-Match):
    a car here already is refused as the arrival refuses it, and so is a record the VIN names that
    is here already, received through another order (409 `service_order_vin_car_here`, ADR-242 T20 —
    «VIN eintragen» joins its stay). Retry-safe: an order whose record already has this VIN is
    received without entering it again. Returns the order's version the arrival judges If-Match
    against — or None when a race joined the order to such a stay after that check: it is received
    then, and no second arrival is recorded."""

    order = orders.get_order_or_404(db, tenant_id=tenant_id, order_id=order_id)
    if order.vehicle_id is not None:
        summary = get_vehicle_summaries(db, [order.vehicle_id]).get(order.vehicle_id)
        if summary is None or summary.vin != normalise_vin(vin):
            raise _vin_present(order)
        return expected_version
    _refuse(order)
    check_version(order.version, expected_version, entity_name="Service order")
    if orders.running_stay(db, tenant_id=tenant_id, car=orders.car_of(order)) is not None:
        raise ConflictError(
            f"{order.vehicle_label} is here already and cannot be received a second time.",
            details={"reason": "service_stay_car_already_here"},
        )
    # The record the VIN names may be here already, received through another order (ADR-242 T20): the
    # arrival would then record nothing, and what the desk typed would be lost. Refused before the VIN
    # is written; «VIN eintragen» enters it, and the order joins that stay. Vehicle's read gives its own
    # refusals (the VIN's spelling, a chassis number's first registration) here too.
    assert order.vehicle_configuration_id is not None  # an order without its record names its configuration
    record_id = find_record_for_configuration_vin(
        db, tenant_id=tenant_id, configuration_id=order.vehicle_configuration_id, vin=vin
    )
    if (
        record_id is not None
        and orders.running_stay(db, tenant_id=tenant_id, car=orders.CarRef(vehicle_id=record_id)) is not None
    ):
        raise ConflictError(
            "The car this VIN names is here already, received through another order: enter the VIN with "
            "«VIN eintragen» and this order joins its stay.",
            details={"reason": "service_order_vin_car_here"},
        )
    entered = enter_vin(
        db,
        tenant_id=tenant_id,
        group_id=group_id,
        order_id=order_id,
        expected_version=expected_version,
        vin=vin,
        actor_id=actor_id,
        also_order_ids=also_order_ids,
        shown_order_ids=shown_order_ids,
        plate_answer=plate_answer,
    )
    # Only a race joins a stay here now (the record received through another order between the read
    # above and the workshop's half): the order is then held by that stay, and no arrival is recorded.
    held = db.scalar(
        select(ServiceOrderStay.id)
        .join(ServiceStay, ServiceStay.id == ServiceOrderStay.stay_id)
        .where(ServiceOrderStay.service_order_id == entered.id, ServiceStay.departed_at.is_(None))
    )
    return None if held is not None else entered.version


@dataclasses.dataclass(frozen=True)
class OtherOrderBeforeVin:
    """Another order of the same car before its VIN, as «VIN eintragen» lists it (plain values)."""

    id: uuid.UUID
    order_number: str
    state: ServiceOrderState
    contact_label: str
    order_date: dt.date
    # Held by the same running stay as the order the VIN is entered on.
    same_stay: bool


def other_orders_before_vin(db: Session, *, tenant_id: uuid.UUID, order_id: uuid.UUID) -> list[OtherOrderBeforeVin]:
    """KAN-862 PR-3b (Anto, 2026-12-03: «the desk sees and confirms»): the other orders of this Betrieb
    naming the order's configuration and no record — exactly the list `enter_vin` judges
    `also_order_ids` against — by order number. Empty once the order has its record. 404 another
    Betrieb's order (rule 7)."""

    order = orders.get_order_or_404(db, tenant_id=tenant_id, order_id=order_id)
    if order.vehicle_id is not None or order.vehicle_configuration_id is None:
        return []
    running = db.scalar(
        select(ServiceOrderStay.stay_id)
        .join(ServiceStay, ServiceStay.id == ServiceOrderStay.stay_id)
        .where(ServiceOrderStay.service_order_id == order.id, ServiceStay.departed_at.is_(None))
    )
    held_by_running = (
        set(db.scalars(select(ServiceOrderStay.service_order_id).where(ServiceOrderStay.stay_id == running)))
        if running is not None
        else set()
    )
    others = [
        row
        for row in _before_vin(db, tenant_id=tenant_id, configuration_id=order.vehicle_configuration_id)
        if row.id != order.id
    ]
    return [
        OtherOrderBeforeVin(
            id=row.id,
            order_number=row.order_number,
            state=row.state,
            contact_label=row.contact_label,
            order_date=row.order_date,
            same_stay=row.id in held_by_running,
        )
        for row in sorted(others, key=lambda row: row.order_number)
    ]
