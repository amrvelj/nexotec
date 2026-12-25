"""Vehicle's own outbox consumers.

Registered in app.consumer_registry: `sales.contract.invoice_requested`
as "vehicle.plate_on_invoice_requested" (KAN-523); and the five facts of a
host taking a configuration (KAN-270), each its own consumer of
`handle_configuration_taken_message` — below; and Stock's two facts of which
records a Betrieb holds in stock (KAN-667), each its own consumer of
`handle_stock_holding_message` (`services/stock_holding.py::CONSUMERS`); and
Aftersales' `aftersales.service_stay.arrived` as "vehicle.odometer_from_service_visit"
(KAN-813, check 24): the mileage read at «Fahrzeug ist da» becomes a reading
with the source «service visit», in the receiving Betrieb's name (the
message's `tenant_id`), on the Swiss day of the arrival (`arrivedOn`). A
lower reading than the last is taken and flagged by the reading's own rule
(FR-V-07). A car merged since is followed to the record it lives on.
And the facts that name a car a dealer group has dealt with (KAN-1339), each its
own consumer of `handle_group_vehicle_message`
(`services/group_vehicle.py::CONSUMERS`), for the list «Fahrzeuge».
And `aftersales.service_order.plate_answered` as "vehicle.plate_on_order_answered"
(KAN-942): what the desk answered about a typed plate that is on another car
(`services/order_plate.py`).

The plate event's contract, as Sales publishes it (`app/sales/services/contract.py
::request_invoice`; the contract is the aggregate, the delivering Betrieb the
`tenant_id`): `groupId` names the group whose register the plate is entered
in; `plate` and `canton` the plate the car leaves with, and `vehicleId` and
`vin` the car — all four null for «ohne Kontrollschild»; `moveFrom` the other cars'
assignments the user confirmed moving it from, each `{plateId, version}`;
`deliveryDate` (may be null) and `requestedOn` (the Swiss day invoicing was
requested) — the plate is valid from the first that is set; `requestedBy`
the user, the recording's actor.

The five configuration facts (KAN-270), each published by its host in the
transaction that stores the id, each carrying `configurationId` (absent
when the host row has none) in the host's Betrieb (`tenant_id`):
`sales.offer.configuration_attached` / `sales.contract.configuration_attached`
(with `slot`: `vehicle` | `trade_in`), `inventory.stock_item.added`,
`inventory.stock_item.configuration_attached` («Konfiguration zuordnen») and
`valuation.created`.
"""

import datetime as dt
import uuid
from collections.abc import Callable

from sqlalchemy.orm import Session

from app.core.outbox_model import OutboxMessage
from app.vehicle.models.vehicle_history import OdometerSource
from app.vehicle.services.configuration_retention import mark_configuration_taken
from app.vehicle.services.group_vehicle import apply_group_vehicle_message
from app.vehicle.services.merge import resolve_merged_id
from app.vehicle.services.order_plate import apply_order_plate_answer
from app.vehicle.services.plate import PlateVersionRef
from app.vehicle.services.plate_handover import record_plate_on_invoice_requested
from app.vehicle.services.stock_holding import apply_stock_holding_message
from app.vehicle.services.stock_purchase_record import apply_stock_purchase_message
from app.vehicle.services.vehicle_history import record_odometer_reading
from app.vehicle.services.workshop_plate import PlateAnswer


def handle_invoice_requested_message(db: Session, message: OutboxMessage) -> None:
    """A contract handed over without a plate (or published before KAN-523)
    records nothing."""

    if message.tenant_id is None:
        raise ValueError(f"sales.contract.invoice_requested message {message.id} has no tenant_id.")
    payload = message.payload or {}
    if not payload.get("plate"):
        return
    valid_from = payload.get("deliveryDate") or payload.get("requestedOn")
    if not valid_from:
        raise ValueError(f"sales.contract.invoice_requested message {message.id} carries a plate but no date.")
    requested_by = payload.get("requestedBy")
    record_plate_on_invoice_requested(
        db,
        tenant_id=message.tenant_id,
        group_id=uuid.UUID(payload["groupId"]),
        vehicle_id=uuid.UUID(payload["vehicleId"]),
        vin=payload.get("vin"),
        plate=payload["plate"],
        canton=payload["canton"],
        valid_from=dt.date.fromisoformat(valid_from),
        move_from=[PlateVersionRef(uuid.UUID(ref["plateId"]), int(ref["version"])) for ref in payload.get("moveFrom") or []],
        actor_id=uuid.UUID(requested_by) if requested_by else None,
    )


def _plate_refs(refs: list[dict]) -> list[PlateVersionRef]:
    return [PlateVersionRef(uuid.UUID(ref["plateId"]), int(ref["version"])) for ref in refs]


def handle_order_plate_answered_message(db: Session, message: OutboxMessage) -> None:
    """KAN-942 (ADR-NEW-942) — an order was saved for a new car on a plate the register knows on another:
    `plateAnswer` names the assignments the desk answered about (never the plate), the group whose
    register it is and who answered; the order names the car by its record or, before its VIN, by its
    configuration, and `orderDate` is the day it holds from. Flushes only."""

    if message.tenant_id is None:
        raise ValueError(f"{message.event_type} message {message.id} has no tenant_id.")
    payload = message.payload or {}
    answered = payload["plateAnswer"]
    joined = _plate_refs([answered["wechselschildWith"]] if answered.get("wechselschildWith") else [])
    vehicle_id = payload.get("vehicleId")
    configuration_id = payload.get("configurationId")
    apply_order_plate_answer(
        db,
        tenant_id=message.tenant_id,
        group_id=uuid.UUID(answered["groupId"]),
        actor_id=uuid.UUID(answered["answeredBy"]),
        answer=PlateAnswer(
            move_from=_plate_refs(answered.get("moveFrom") or []), wechselschild_with=joined[0] if joined else None
        ),
        day=dt.date.fromisoformat(payload["orderDate"]),
        vehicle_id=resolve_merged_id(db, uuid.UUID(vehicle_id)) if vehicle_id else None,
        configuration_id=uuid.UUID(configuration_id) if configuration_id else None,
    )


def handle_configuration_taken_message(db: Session, message: OutboxMessage) -> None:
    """KAN-270 — a host took a configuration: its `configurationId` is
    stamped taken (`first_taken_at`, the moment the host's fact occurred) in
    the host's Betrieb, the message's `tenant_id`; a configuration once taken
    is kept for good (`services/configuration_retention.py`). A fact without
    one (a stock item or valuation with no configuration, or published before
    KAN-270) stamps nothing, and so does a second fact for a configuration
    already stamped or one naming a configuration that is gone."""

    if message.tenant_id is None:
        raise ValueError(f"{message.event_type} message {message.id} has no tenant_id.")
    configuration_id = (message.payload or {}).get("configurationId")
    if not configuration_id:
        return
    mark_configuration_taken(
        db, tenant_id=message.tenant_id, configuration_id=uuid.UUID(configuration_id), taken_at=message.occurred_at
    )


def handle_stock_holding_message(db: Session, message: OutboxMessage) -> None:
    """KAN-667 — Stock's two facts that say which records a Betrieb holds in
    stock: `inventory.pipeline_vehicle.vin_assigned` (the item got its record,
    `vehicleId`; `stockNumber` since KAN-667) and `inventory.stock_item.sold`
    (the item left stock). The stock item is the aggregate, its Betrieb the
    `tenant_id`. Merged order-free into `vehicle_stock_holding`
    (`services/stock_holding.py`), which the identity PATCH reads."""

    apply_stock_holding_message(db, message)


def handle_stock_purchase_message(db: Session, message: OutboxMessage) -> None:
    """KAN-949 — `inventory.pipeline_vehicle.vin_assigned` as
    "vehicle.record_on_stock_purchase": the bought car's record takes its
    configuration's catalogue variant and first registration where it has
    none, the configuration is linked to it and the item's mileage becomes a
    reading (`services/stock_purchase_record.py`). Flushes only; the harness
    commits it with the processed-event row."""

    apply_stock_purchase_message(db, message)


def handle_stay_arrived_message(db: Session, message: OutboxMessage) -> None:
    """KAN-813 — Aftersales received a car: its mileage is recorded on the car's record.
    Flushes only; the harness commits it with the processed-event row, so a redelivery
    records nothing twice."""

    if message.tenant_id is None:
        raise ValueError(f"aftersales.service_stay.arrived message {message.id} has no tenant_id.")
    payload = message.payload or {}
    if not payload.get("vehicleId"):
        # KAN-862 (ADR-242 (4)): a car received before its VIN has no record to read on; its
        # mileage reaches the record when the VIN arrives, with the arrival's day.
        return
    record_odometer_reading(
        db,
        vehicle_id=resolve_merged_id(db, uuid.UUID(payload["vehicleId"])),
        value=int(payload["arrivalMileage"]),
        reading_date=dt.date.fromisoformat(payload["arrivedOn"]),
        source=OdometerSource.SERVICE_VISIT,
        recording_tenant_id=message.tenant_id,
        commit=False,
    )


def handle_stay_departed_message(db: Session, message: OutboxMessage) -> None:
    """KAN-817 — a car left Aftersales: the mileage read at the handover is recorded on the car's
    record (section 6). A departure nobody read a mileage at («Fahrzeug geht: festhalten» on a
    cancelled order) records nothing. Flushes only; the harness commits it with the
    processed-event row, so a redelivery records nothing twice."""

    if message.tenant_id is None:
        raise ValueError(f"aftersales.service_stay.departed message {message.id} has no tenant_id.")
    payload = message.payload or {}
    if payload.get("departureMileage") is None:
        return
    if not payload.get("vehicleId"):
        # KAN-862 (ADR-242 (4)): a car that leaves before its VIN has no record to read on.
        return
    record_odometer_reading(
        db,
        vehicle_id=resolve_merged_id(db, uuid.UUID(payload["vehicleId"])),
        value=int(payload["departureMileage"]),
        reading_date=dt.date.fromisoformat(payload["departedOn"]),
        source=OdometerSource.SERVICE_VISIT,
        recording_tenant_id=message.tenant_id,
        commit=False,
    )


def handle_stay_vehicle_identified_message(db: Session, message: OutboxMessage) -> None:
    """KAN-862 (ADR-242 (4), criterion 4) — a stay received before its VIN got the car's record:
    the mileage read at its arrival is recorded on the record with the arrival's day, and a
    departure's too when the car already left. Flushes only; the harness commits it with the
    processed-event row, so a redelivery records nothing twice."""

    if message.tenant_id is None:
        raise ValueError(f"aftersales.service_stay.vehicle_identified message {message.id} has no tenant_id.")
    payload = message.payload or {}
    if not payload.get("vehicleId"):
        raise ValueError(f"aftersales.service_stay.vehicle_identified message {message.id} names no vehicleId.")
    vehicle_id = resolve_merged_id(db, uuid.UUID(payload["vehicleId"]))
    readings = [(payload.get("arrivalMileage"), payload.get("arrivedOn"))]
    if payload.get("departureMileage") is not None:
        readings.append((payload["departureMileage"], payload.get("departedOn")))
    for value, day in readings:
        if value is None or not day:
            continue
        record_odometer_reading(
            db,
            vehicle_id=vehicle_id,
            value=int(value),
            reading_date=dt.date.fromisoformat(day),
            source=OdometerSource.SERVICE_VISIT,
            recording_tenant_id=message.tenant_id,
            commit=False,
        )


def handle_group_vehicle_message(db: Session, message: OutboxMessage) -> None:
    """KAN-1339: a fact that names a car (`vehicleId`) one of a dealer group's Betriebe (the
    message's `tenant_id`; Contact's fact names the group itself) has dealt with: the car is in
    that group's list from now on. A fact naming no car notes nothing. Flushes only; the harness
    commits it with the processed-event row, and a redelivery adds nothing."""

    apply_group_vehicle_message(db, message)


def stock_fact_consumers() -> list[tuple[str, str, Callable[[Session, OutboxMessage], None]]]:
    """(event type, consumer name, handler) of every Vehicle consumer of Stock's
    facts about the records a Betrieb holds — the worker registers exactly these:
    the stock-holding projection (KAN-667) and, on `vin_assigned`, the bought car's
    record learning the car (KAN-949)."""

    from app.vehicle.services.stock_holding import CONSUMERS as stock_holding_consumers
    from app.vehicle.services.stock_purchase_record import CONSUMER_NAME, EVENT_TYPE

    return [
        *((event, name, handle_stock_holding_message) for event, name in stock_holding_consumers.items()),
        (EVENT_TYPE, CONSUMER_NAME, handle_stock_purchase_message),
    ]


def group_vehicle_consumers() -> list[tuple[str, str, Callable[[Session, OutboxMessage], None]]]:
    """(event type, consumer name, handler) of Vehicle's consumers of the facts that name a car a
    dealer group has dealt with (KAN-1339): the worker registers exactly these."""

    from app.vehicle.services.group_vehicle import CONSUMERS as group_vehicle_facts

    return [(event, name, handle_group_vehicle_message) for event, name in group_vehicle_facts.items()]
