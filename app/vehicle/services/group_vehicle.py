"""The vehicle records a dealer group knows (KAN-1339, KAN-1112; ADR-043 as amended).

Looking a car up by what its papers say is global: a full VIN or a Stammnummer finds any record, for
any dealer. The list «Fahrzeuge» is not: it shows only the cars the caller's group has dealt with
(Anto, 2026-12-15 and 2026-12-22), so no dealer can browse the platform's cars. Nor is a vehicle number
(F-000123), which is handed out in order and could be counted through: it finds only a car the group
knows (KAN-1672). This module keeps that knowledge in Vehicle's own table (`vehicle_group_vehicle`) and
answers both with one rule (`known_vehicles_only`; `known_vehicle_by_number`).

**Known** is a car one of the group's Betriebe has or had in stock, in a workshop order, in a
valuation, in an offer or a contract, or linked to one of the group's contacts; and one Vehicle
itself holds a row of the group's about: its Kontrollschild, a mileage or an accessory it recorded,
a configuration of its that is linked to the car, the record it entered with «Neues Fahrzeug».

**Who writes it.** Vehicle sits below the contexts that know (ADR-131), so it never asks them:

- their facts, through the outbox (`CONSUMERS`), each naming the record as `payload.vehicleId`;
- Vehicle's own writes, in their transaction (`note_betrieb_knows`, `note_group_knows`);
- the fill (`app/group_vehicle_fill.py`, a composition root) from what each context holds, daily
  and at staging's start: the cars older than the consumers, and any fact missed since.

Every write only adds, so it is idempotent and order-free. A merge moves the rows onto the survivor
(`follow_merge`); a write naming a merged record lands on the live one.

**What the list adds while the projection is behind.** Facts committed but not yet consumed are read
from the outbox too (pending rows only; ADR-145's «outbox first, projection second»), so a car shows
as soon as it is bought, and on staging, which runs no worker. A dead-lettered fact is not read: the
next daily fill adds its car. Until the first fill is recorded (`GroupVehicleFill`) the list also
reads Vehicle's own rows of the caller's group. Neither ever names another group's car.

`group_id` is always the caller's own (the token's) or, on a write, the group of the Betrieb whose
fact or row it is (rule 7; this file is on `test_no_ambient_group_read.py`'s list).
"""

import datetime as dt
import uuid
from collections.abc import Collection, Iterable
from typing import Any

from sqlalchemy import ColumnElement, Select, delete, exists, select, union
from sqlalchemy.dialects.postgresql import insert as postgresql_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from app.core.base import utcnow
from app.core.outbox_model import OutboxMessage
from app.core.unpublished_facts import payload_text, pending
from app.core.uuid7 import uuid7
from app.platform.public import dealer_group_ids_of, dealership_ids_of_group
from app.vehicle.models.configuration import VehicleConfiguration
from app.vehicle.models.group_vehicle import GroupVehicle, GroupVehicleFill
from app.vehicle.models.plate import VehiclePlate
from app.vehicle.models.stock_holding import VehicleStockHolding
from app.vehicle.models.vehicle_history import VehicleAccessory, VehicleOdometerReading
from app.vehicle.models.vehicle_mdm import VehicleMdm
from app.vehicle.services.merge_chain import find_merged_vehicle_ids, live_record_id_of, merged_vehicle_chain

# Contact stamps its facts with the contact's dealer group; every other producer with its Betrieb.
PARTY_LINKED = "contact.vehicle_party.linked"

# Event type -> Vehicle's consumer of it. Each fact names the record as `payload.vehicleId`, or names
# none (an order before the car's VIN, a valuation of a car not in the register): then nothing is noted.
CONSUMERS: dict[str, str] = {
    "inventory.pipeline_vehicle.vin_assigned": "vehicle.group_vehicle_on_vin_assigned",
    "aftersales.service_order.created": "vehicle.group_vehicle_on_service_order_created",
    "aftersales.service_order.vehicle_identified": "vehicle.group_vehicle_on_service_order_vehicle_identified",
    "valuation.created": "vehicle.group_vehicle_on_valuation_created",
    "sales.offer.trade_in_vehicle_linked": "vehicle.group_vehicle_on_offer_trade_in",
    "sales.contract.trade_in_vehicle_linked": "vehicle.group_vehicle_on_contract_trade_in",
    PARTY_LINKED: "vehicle.group_vehicle_on_vehicle_party_linked",
}

_BATCH = 500

# (dealer group, vehicle record)
Pair = tuple[uuid.UUID, uuid.UUID]


# --- writes, commit-free: the caller's transaction, the consumer harness or the fill commits ---------


def note_group_knows(db: Session, *, group_id: uuid.UUID, vehicle_id: uuid.UUID) -> bool:
    """The group knows this car from now on. Returns whether that was new."""

    return note_vehicles_known_to_groups(db, [(group_id, vehicle_id)]) == 1


def note_betrieb_knows(db: Session, *, tenant_id: uuid.UUID, vehicle_id: uuid.UUID) -> bool:
    """The group of this Betrieb knows the car; a Betrieb that does not exist notes nothing."""

    group_id = dealer_group_ids_of(db, [tenant_id]).get(tenant_id)
    return group_id is not None and note_group_knows(db, group_id=group_id, vehicle_id=vehicle_id)


def note_vehicles_known_to_groups(db: Session, pairs: Iterable[Pair]) -> int:
    """Adds each pair the projection does not hold, on the record the car lives on, and returns how
    many were new. A pair naming no vehicle record is dropped: it is its owner's dangling reference,
    which its owner's reconciliation reports. Written in one order (group, record), so two runs at
    once wait for each other instead of deadlocking."""

    named = sorted(set(pairs))
    added = 0
    for start in range(0, len(named), _BATCH):
        batch = named[start : start + _BATCH]
        vehicle_ids = {vehicle_id for _group_id, vehicle_id in batch}
        live = _live_records(db, vehicle_ids)
        rows = sorted({(group_id, live[vehicle_id]) for group_id, vehicle_id in batch if vehicle_id in live})
        added += _insert_missing(db, [(group_id, vehicle_id, None) for group_id, vehicle_id in rows])
    return added


def follow_merge(db: Session, *, duplicate_id: uuid.UUID, survivor_id: uuid.UUID) -> int:
    """FR-V-12: every group that knew the duplicate knows the survivor, since when it knew the
    duplicate; one that knew both keeps the survivor's row. Returns the rows taken off the duplicate."""

    rows = db.execute(
        select(GroupVehicle.group_id, GroupVehicle.known_since)
        .where(GroupVehicle.vehicle_id == duplicate_id)
        .order_by(GroupVehicle.group_id)
    ).all()
    _insert_missing(db, [(group_id, survivor_id, known_since) for group_id, known_since in rows])
    db.execute(
        delete(GroupVehicle)
        .where(GroupVehicle.vehicle_id == duplicate_id)
        .execution_options(synchronize_session=False)
    )
    return len(rows)


def follow_missed_merges(db: Session) -> int:
    """The rows that name a merged record: written by a transaction that read the record before its
    merge committed and committed after it. The fill moves them; their cars are missing from the
    list until then. Returns how many were moved."""

    duplicates = db.scalars(
        select(GroupVehicle.vehicle_id)
        .join(VehicleMdm, VehicleMdm.id == GroupVehicle.vehicle_id)
        .where(VehicleMdm.merged_into_vehicle_id.is_not(None))
        .distinct()
        .order_by(GroupVehicle.vehicle_id)
    ).all()
    return sum(
        follow_merge(db, duplicate_id=duplicate_id, survivor_id=merged_vehicle_chain(db, duplicate_id)[-1])
        for duplicate_id in duplicates
    )


def _live_records(db: Session, vehicle_ids: Collection[uuid.UUID]) -> dict[uuid.UUID, uuid.UUID]:
    """Each id that names a record, with the record the car lives on (FR-V-12)."""

    existing = set(db.scalars(select(VehicleMdm.id).where(VehicleMdm.id.in_(list(vehicle_ids)))).all())
    merged = find_merged_vehicle_ids(db, existing)
    return {
        vehicle_id: merged_vehicle_chain(db, vehicle_id)[-1] if vehicle_id in merged else vehicle_id
        for vehicle_id in existing
    }


def _insert_missing(db: Session, rows: list[tuple[uuid.UUID, uuid.UUID, dt.datetime | None]]) -> int:
    if not rows:
        return 0
    now = utcnow()
    insert = postgresql_insert if db.get_bind().dialect.name == "postgresql" else sqlite_insert
    inserted = db.execute(
        insert(GroupVehicle)
        .values(
            [
                {"id": uuid7(), "group_id": group_id, "vehicle_id": vehicle_id, "known_since": known_since or now}
                for group_id, vehicle_id, known_since in rows
            ]
        )
        .on_conflict_do_nothing(index_elements=["group_id", "vehicle_id"])
        .returning(GroupVehicle.id)
    )
    return len(inserted.all())


def apply_group_vehicle_message(db: Session, message: OutboxMessage) -> None:
    """One of `CONSUMERS`' facts, as its consumer receives it."""

    if message.event_type not in CONSUMERS:
        raise ValueError(f"{message.event_type} is not a fact that names a car a group knows.")
    if message.tenant_id is None:
        raise ValueError(f"{message.event_type} message {message.id} has no tenant_id.")
    named = (message.payload or {}).get("vehicleId")
    if not named:
        return
    vehicle_id = uuid.UUID(named)
    if message.event_type == PARTY_LINKED:
        note_group_knows(db, group_id=message.tenant_id, vehicle_id=vehicle_id)
    else:
        note_betrieb_knows(db, tenant_id=message.tenant_id, vehicle_id=vehicle_id)


# --- what the list and the lookup ask ----------------------------------------------------------------


def known_vehicles_only(db: Session, *, group_id: uuid.UUID) -> ColumnElement[bool]:
    """The scope of the list and of a vehicle number: `vehicle_mdm` rows the caller's group knows. One
    subquery of ids, never an OR of several, so the list stays one read over the group's own cars
    whatever the register holds."""

    dealership_ids = dealership_ids_of_group(db, dealer_group_id=group_id)
    # Read before the projection: a fact consumed between the two reads is in both, never in neither.
    in_flight = _records_named_in_pending_facts(db, group_id=group_id, dealership_ids=dealership_ids)
    known: list[Select[tuple[uuid.UUID]]] = [
        select(GroupVehicle.vehicle_id).where(GroupVehicle.group_id == group_id)
    ]
    if in_flight:
        known.append(select(VehicleMdm.id).where(VehicleMdm.id.in_(in_flight)))
    if not group_vehicle_fill_recorded(db):
        known += _own_rows_of(group_id=group_id, dealership_ids=dealership_ids)
    return VehicleMdm.id.in_(union(*known) if len(known) > 1 else known[0])


def known_vehicle_by_number(db: Session, vehicle_number: str, *, group_id: uuid.UUID) -> VehicleMdm | None:
    """KAN-1672: the record of this whole vehicle number, if the caller's group knows the car; None for
    another car as for a number that does not exist, after the same two reads and the rule's own. A
    merged-away number gives its own record, known when the record the car lives on is: a merge moves the
    group's row there (FR-V-12). That record is read with the number, not by a walk of its own, whose
    extra reads would tell another group's merged number from one that does not exist."""

    is_the_number = VehicleMdm.vehicle_number == vehicle_number
    found, live_id = db.execute(
        select(VehicleMdm, live_record_id_of(is_the_number)).where(is_the_number)
    ).one_or_none() or (None, None)
    known = db.scalar(
        select(VehicleMdm.id).where(VehicleMdm.id == live_id, known_vehicles_only(db, group_id=group_id))
    )
    return found if known is not None else None


def known_to_group(vehicle_id: Any, group_id: Any) -> ColumnElement[bool]:
    """Whether the projection holds this (record, dealer group), two columns of another table:
    Vehicle's nightly reconciliation asks it of every owner's rows. Reads nothing itself."""

    return exists().where(GroupVehicle.vehicle_id == vehicle_id, GroupVehicle.group_id == group_id)


def _records_named_in_pending_facts(
    db: Session, *, group_id: uuid.UUID, dealership_ids: Collection[uuid.UUID]
) -> list[uuid.UUID]:
    """The live records the group's facts name that no consumer has seen yet and the projection does
    not hold. Few with a worker running; on staging, without one, those since the last start."""

    vehicle_id = payload_text("vehicleId")
    named = {
        uuid.UUID(value)
        for value in db.scalars(
            select(vehicle_id)
            .where(
                pending(),
                OutboxMessage.event_type.in_(list(CONSUMERS)),
                OutboxMessage.tenant_id.in_([*dealership_ids, group_id]),
                vehicle_id.is_not(None),
            )
            .distinct()
        )
    }
    if not named:
        return []
    known = set(
        db.scalars(
            select(GroupVehicle.vehicle_id).where(
                GroupVehicle.group_id == group_id, GroupVehicle.vehicle_id.in_(named)
            )
        )
    )
    return sorted(set(_live_records(db, named - known).values()))


def _own_rows_of(
    *, group_id: uuid.UUID, dealership_ids: Collection[uuid.UUID]
) -> list[Select[tuple[uuid.UUID]]]:
    """Vehicle's own rows that name a car, of the group and its Betriebe: what the list has before
    the first fill."""

    betriebe = list(dealership_ids)
    held = VehicleStockHolding.vehicle_id
    configured = VehicleConfiguration.vehicle_id
    return [
        select(VehiclePlate.vehicle_id).where(VehiclePlate.group_id == group_id),
        select(VehicleOdometerReading.vehicle_id).where(VehicleOdometerReading.recording_tenant_id.in_(betriebe)),
        select(VehicleAccessory.vehicle_id).where(VehicleAccessory.recording_tenant_id.in_(betriebe)),
        select(held).where(VehicleStockHolding.tenant_id.in_(betriebe), held.is_not(None)),  # type: ignore[arg-type,list-item]
        select(configured).where(VehicleConfiguration.tenant_id.in_(betriebe), configured.is_not(None)),  # type: ignore[arg-type,list-item]
    ]


# --- the fill (app/group_vehicle_fill.py) ------------------------------------------------------------


def group_vehicle_fill_recorded(db: Session) -> bool:
    """Whether the projection was filled completely once in this environment."""

    return db.scalar(select(exists().select_from(GroupVehicleFill))) or False


def record_group_vehicle_fill(db: Session, *, rows_added: int) -> None:
    """Records the first complete fill; a later one changes nothing. Commit-free."""

    if not group_vehicle_fill_recorded(db):
        db.add(GroupVehicleFill(rows_added=rows_added))
        db.flush()


def note_vehicles_known_to_betriebe(db: Session, named: Iterable[tuple[uuid.UUID, uuid.UUID]]) -> int:
    """`note_vehicles_known_to_groups` for (Betrieb, record) pairs; a Betrieb that does not exist is left out."""

    rows = set(named)
    groups = dealer_group_ids_of(db, {tenant_id for tenant_id, _vehicle_id in rows})
    return note_vehicles_known_to_groups(
        db, {(groups[tenant_id], vehicle_id) for tenant_id, vehicle_id in rows if tenant_id in groups}
    )


def note_vehicles_vehicle_holds(db: Session) -> int:
    """The fill's own half: every car Vehicle's own rows name, over all groups, after moving the rows
    a merge missed. Returns how many cars were new to a group."""

    follow_missed_merges(db)
    added = note_vehicles_known_to_groups(
        db,
        [(group_id, vehicle_id) for group_id, vehicle_id in db.execute(
            select(VehiclePlate.group_id, VehiclePlate.vehicle_id).distinct()
        )],
    )
    for tenant, vehicle in (
        (VehicleOdometerReading.recording_tenant_id, VehicleOdometerReading.vehicle_id),
        (VehicleAccessory.recording_tenant_id, VehicleAccessory.vehicle_id),
        (VehicleStockHolding.tenant_id, VehicleStockHolding.vehicle_id),
        (VehicleConfiguration.tenant_id, VehicleConfiguration.vehicle_id),
    ):
        rows = db.execute(select(tenant, vehicle).where(vehicle.is_not(None)).distinct())
        added += note_vehicles_known_to_betriebe(db, [(tenant_id, vehicle_id) for tenant_id, vehicle_id in rows])
    return added
