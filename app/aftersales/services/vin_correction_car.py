"""What is the car's whose VIN is corrected, and what the other car's (KAN-935, ruling 234).

A VIN typed wrong puts two cars on one record: the one it was typed for, and the one that really has
it. This module reads which orders and arrivals are whose, from the workshop's own rows and the
orders' histories; `vin_correction.py` moves them. It writes nothing.

**Whose arrival it is: the one rule** (`Arrival.received_for`, `own_arrivals`). An arrival belongs to
the orders the car was received for, and a car has exactly the arrivals received for no order but its
own. Everything about stays follows from it, for either car alike: which visits go with their mileages
to the corrected record, whose the running stay is, whose own arrival had ended in it (that car is here
again under it, unless it left since), and which past visits were this car's.

Which orders those are is read in one of two places:

- **the stay**, when it names a configuration: the car was received before its VIN, and «VIN eintragen»
  hands the stay the configuration of the orders the desk confirmed. They are the orders naming it,
  whichever of them the car was received on.
- **the orders' history**, when the car was received on a record, or when its stay had ended in another
  one and no row is left: the order of «Fahrzeug ist da» (`receivedOnOrderId`), or without that key every
  order the arrival was written on; never one the desk told apart from that stay since. The key is not
  written before the VIN, so an order that joined the ended stay after the arrival is not found. Nor is it
  in an older history, which names the orders of both cars: a past visit then goes only with all of them,
  and the running stay is the car's whose VIN is corrected, the one in the house.

**Which orders are the car's.** Those naming the order's configuration, always. Further ones name the
wrong record too, and the desk says whose they are (as for the entry, ADR-242 T16, T22):

- *shown*: every order of the running stay (decision 61), and of this car's past visits those opened
  since the entry or with a car typed for themselves;
- *proposed*: those of a stay of this car that were opened since the entry, and every one of the running
  stay that typed this car again. The workshop knows a car before its VIN by its plate (Anto,
  2026-12-02): **the same plate** is this car typed again, unless the desk told the two apart; any other
  typed car is the other one, not proposed, and its own past visits are not shown either. One the desk
  took along in an earlier correction is this car's, whatever its plate.

Orders naming one configuration are one car's: `whole` lists and proposes them together.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import uuid
from collections import defaultdict
from collections.abc import Collection, Iterable, Mapping

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.aftersales.models.service_order import ServiceOrder, ServiceOrderState
from app.aftersales.models.service_stay import ServiceOrderStay, ServiceStay
from app.aftersales.services import service_order as orders
from app.aftersales.services.car_before_vin import configuration_plates, normalised_plate
from app.core.audit import list_audit_events
from app.core.audit_model import AuditEvent
from app.vehicle.public import get_vehicle_summaries

CORRECTED_ACTION = "service_order_vin_corrected"
_VIN_ACTIONS = ("service_order_vin_entered", CORRECTED_ACTION)
_LEFT_STAY_ACTION = "service_order_left_stay"


@dataclasses.dataclass(frozen=True)
class Arrival:
    """«Fahrzeug ist da», whether its stay is a row still or was ended in another."""

    # As the orders' history recorded it; None when no order of the record knows it, only the stay itself.
    event: AuditEvent | None
    # The orders the car was received for (module docstring); never empty.
    received_for: frozenset[uuid.UUID]
    # The car left the house after it, with whichever stay held its orders then.
    left_since: bool


@dataclasses.dataclass(frozen=True)
class Car:
    """The car whose VIN was entered on the order's configuration, as this Betrieb holds it."""

    # Every order naming the configuration, and the further ones the desk is shown; in id order.
    named: list[ServiceOrder]
    others: list[ServiceOrder]
    # The others opened for this car, as far as the orders' history and the plates tell.
    proposed: set[uuid.UUID]
    # The others in the running stay, and those opened for this car that left with it in a past visit:
    # ready for billing they stop the correction, whatever the desk ticks.
    here_together: set[uuid.UUID]
    running: ServiceStay | None
    # Every stay naming the wrong record or the configuration; and stay id -> its arrival, of stays
    # that were ended in another one too.
    stays: list[ServiceStay]
    arrivals: dict[uuid.UUID, Arrival]
    # Configuration id -> the plate the car was typed with, of every order listed.
    plates: dict[uuid.UUID, str]


def order_history(db: Session, order: ServiceOrder) -> list[AuditEvent]:
    return list_audit_events(db, entity_type=orders.ENTITY_TYPE, entity_id=order.id, tenant_id=order.tenant_id)


def configurations(rows: Iterable[ServiceOrder]) -> set[uuid.UUID]:
    return {row.vehicle_configuration_id for row in rows if row.vehicle_configuration_id is not None}


def plate_of(row: ServiceOrder, plates: Mapping[uuid.UUID, str]) -> str | None:
    """The plate the order's car was typed with; none for a car chosen among the vehicles."""

    return plates.get(row.vehicle_configuration_id) if row.vehicle_configuration_id is not None else None


def own_arrivals(arrivals: Mapping[uuid.UUID, Arrival], rows: Iterable[ServiceOrder]) -> dict[uuid.UUID, Arrival]:
    """The arrivals of the car whose orders are `rows`, by stay id: received for no other order."""

    ids = {row.id for row in rows}
    return {stay_id: arrival for stay_id, arrival in arrivals.items() if arrival.received_for <= ids}


def _arrivals(
    history: Mapping[uuid.UUID, Iterable[AuditEvent]],
    *,
    rows: Collection[ServiceOrder],
    named: Collection[ServiceOrder],
    stays: Iterable[ServiceStay],
    running: ServiceStay,
    departures: Mapping[uuid.UUID, Collection[dt.datetime]],
) -> dict[uuid.UUID, Arrival]:
    """Stay id -> its arrival, of every stay that names a configuration and every arrival written on the
    orders of `history`."""

    by_configuration = {
        stay.id: {row.id for row in rows if row.vehicle_configuration_id == stay.vehicle_configuration_id}
        for stay in stays
        if stay.vehicle_configuration_id is not None
    }
    events: dict[uuid.UUID, AuditEvent] = {}
    received: defaultdict[uuid.UUID, set[uuid.UUID]] = defaultdict(set)
    told_apart: defaultdict[uuid.UUID, set[uuid.UUID]] = defaultdict(set)
    for order_id, written in history.items():
        for event in written:
            if event.action == "service_order_car_arrived" and event.after:
                stay_id, received_on = uuid.UUID(event.after["stayId"]), event.after.get("receivedOnOrderId")
                events[stay_id] = event
                received[stay_id].add(uuid.UUID(received_on) if received_on else order_id)
            elif event.action == _LEFT_STAY_ACTION and event.before:
                told_apart[uuid.UUID(event.before["stayId"])].add(order_id)
    named_ids = {row.id for row in named}
    arrivals = {}
    for stay_id in by_configuration.keys() | events.keys():
        received_for = by_configuration.get(stay_id) or received[stay_id] - told_apart[stay_id]
        if stay_id == running.id:  # an older history names both cars' orders: the car in the house is this one
            received_for = received_for & named_ids or received_for
        if received_for:
            recorded = events.get(stay_id)
            arrivals[stay_id] = Arrival(
                event=recorded,
                received_for=frozenset(received_for),
                left_since=recorded is not None and any(
                    departed_at > recorded.created_at
                    for each in received_for
                    for departed_at in departures.get(each, ())
                ),
            )
    return arrivals


def _corrected_on(order: ServiceOrder, history: Iterable[AuditEvent]) -> set[str]:
    """The orders whose correction this order followed, its own included, by number."""

    return {
        (event.after or {}).get("vinCorrectedOn") or order.order_number
        for event in history
        if event.action == CORRECTED_ACTION
    }


def _told_apart_from(history: Iterable[AuditEvent]) -> set[str]:
    """The orders the desk told this order apart from, by number."""

    return {event.after["toldApartFrom"] for event in history if event.action == _LEFT_STAY_ACTION and event.after}


def read_car(db: Session, order: ServiceOrder) -> Car:
    """The car of an order whose VIN was entered on it (it names the record and the configuration)."""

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
    further = [row for row in rows if row.vehicle_configuration_id != order.vehicle_configuration_id]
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
    departures: defaultdict[uuid.UUID, set[dt.datetime]] = defaultdict(set)
    for order_id, stay_id, departed_at in db.execute(
        select(ServiceOrderStay.service_order_id, ServiceStay.id, ServiceStay.departed_at)
        .join(ServiceStay, ServiceStay.id == ServiceOrderStay.stay_id)
        .where(ServiceOrderStay.service_order_id.in_(stays_of))
    ):
        stays_of[order_id].add(stay_id)
        if departed_at is not None:
            departures[order_id].add(departed_at)
    plates = configuration_plates(db, tenant_id=order.tenant_id, configuration_ids=configurations(rows))
    running = next((stay for stay in stays if stay.departed_at is None and stay.id in stays_of[order.id]), None)
    if running is None:
        return Car(
            named=named, others=[], proposed=set(), here_together=set(), running=None, stays=stays, arrivals={},
            plates=plates,
        )

    history = {row.id: order_history(db, row) for row in rows}
    arrivals = _arrivals(history, rows=rows, named=named, stays=stays, running=running, departures=departures)

    def held(among: Iterable[ServiceOrder], *, by_visits_of: Iterable[ServiceOrder]) -> set[uuid.UUID]:
        visits = own_arrivals(arrivals, by_visits_of).keys()
        return {row.id for row in among if stays_of[row.id] & visits}

    def whole(ids: set[uuid.UUID]) -> set[uuid.UUID]:
        """With every order naming a configuration one of them names: they are one car's."""

        named_too = configurations(row for row in further if row.id in ids)
        return ids | {row.id for row in further if row.vehicle_configuration_id in named_too}

    def told_apart(one: ServiceOrder, other: ServiceOrder) -> bool:
        return one.order_number in _told_apart_from(history[other.id]) or (
            other.order_number in _told_apart_from(history[one.id])
        )

    entered_at = max((e.created_at for e in history[order.id] if e.action in _VIN_ACTIONS), default=None)
    corrected_on = set().union(*(_corrected_on(row, history[row.id]) for row in named))
    # Moved with this car once, as the desk confirmed.
    together = [row for row in further if _corrected_on(row, history[row.id]) & corrected_on]
    # Opened since the VIN was entered: for the record it named then, or with a car typed for itself.
    since = [row for row in further if entered_at is None or row.created_at > entered_at]
    since_for_the_record = [row for row in since if row.vehicle_configuration_id is None]
    typed = [row for row in further if row.vehicle_configuration_id is not None]
    # Another car, as the desk said on that order or on one of ours.
    another_car = whole({row.id for row in typed if any(told_apart(row, ours) for ours in named)})
    our_plate = normalised_plate(plate_of(order, plates) or "")
    typed_again = [
        row for row in typed
        if our_plate and normalised_plate(plate_of(row, plates) or "") == our_plate and row.id not in another_car
    ]

    in_running = {row.id for row in further if running.id in stays_of[row.id]}
    typed_again_here = [row for row in typed_again if row.id in in_running]
    known = [*together, *since_for_the_record, *(row for row in since if row in typed_again)]
    # A past visit received for a typed car proves nothing about this one: with our plate its orders are
    # shown, not proposed.
    this_cars = [*named, *together, *since_for_the_record, *typed_again_here]
    shown = whole(in_running | held([*together, *since, *typed], by_visits_of=[*this_cars, *typed_again]))
    return Car(
        named=named,
        others=[row for row in further if row.id in shown],
        proposed=whole({row.id for row in typed_again_here} | held(known, by_visits_of=this_cars)),
        here_together=in_running | held(known, by_visits_of=named),
        running=running,
        stays=stays,
        arrivals=arrivals,
        plates=plates,
    )


# --- what the dialog shows --------------------------------------------------------------------------


@dataclasses.dataclass(frozen=True)
class CorrectionOrder:
    """Another order of the car or of its stays, as «VIN korrigieren» lists it (plain values)."""

    id: uuid.UUID
    order_number: str
    state: ServiceOrderState
    contact_label: str
    order_date: dt.date
    # The orders naming one configuration follow together or not at all; its plate tells the cars apart.
    vehicle_configuration_id: uuid.UUID | None
    plate: str | None
    # Names the car the VIN was entered on: follows, whatever the desk ticks.
    always_follows: bool
    proposed: bool


@dataclasses.dataclass(frozen=True)
class CorrectionScope:
    vin: str | None
    # The plate the order's own car was typed with.
    plate: str | None
    orders: list[CorrectionOrder]


def correction_scope(db: Session, *, tenant_id: uuid.UUID, order_id: uuid.UUID) -> CorrectionScope:
    """The VIN the car carries now and the other orders the correction reaches, by order number —
    exactly the list `correct_vin` judges `shown_order_ids` against. All empty where no VIN was
    entered on the order. 404 another Betrieb's order (rule 7)."""

    order = orders.get_order_or_404(db, tenant_id=tenant_id, order_id=order_id)
    if order.vehicle_id is None or order.vehicle_configuration_id is None:
        return CorrectionScope(vin=None, plate=None, orders=[])
    car = read_car(db, order)
    summary = get_vehicle_summaries(db, [order.vehicle_id]).get(order.vehicle_id)
    named_ids = {row.id for row in car.named}
    return CorrectionScope(
        vin=summary.vin if summary is not None else None,
        plate=plate_of(order, car.plates),
        orders=[
            CorrectionOrder(
                id=row.id,
                order_number=row.order_number,
                state=row.state,
                contact_label=row.contact_label,
                order_date=row.order_date,
                vehicle_configuration_id=row.vehicle_configuration_id,
                plate=plate_of(row, car.plates),
                always_follows=row.id in named_ids,
                proposed=row.id in named_ids or row.id in car.proposed,
            )
            for row in sorted([*car.named, *car.others], key=lambda row: row.order_number)
            if row.id != order.id
        ],
    )
