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

**What the list reads** (KAN-1112, ADR-NEW-1112): `known_rows`. A row carries the values the list
sorts and filters by (`list_values.py`), so nearly always the list is one read of the group's rows. The
cars it cannot read there, those above and the ones whose row is out of date (a plate that changed at
midnight, a row nobody has worked out), are worked out live and added to it.

`group_id` is always the caller's own (the token's) or, on a write, the group of the Betrieb whose
fact or row it is (rule 7; this file is on `test_no_ambient_group_read.py`'s list).
"""

import dataclasses
import datetime as dt
import uuid
from collections.abc import Callable, Collection, Iterable
from typing import Any

from sqlalchemy import ColumnElement, Select, delete, exists, select, union, union_all
from sqlalchemy.dialects.postgresql import insert as postgresql_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session, aliased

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
from app.vehicle.services import list_values  # the module: it needs this one, through `plate`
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


def note_vehicles_known_to_groups(db: Session, pairs: Iterable[Pair], *, work_out: bool = True) -> int:
    """Adds each pair the projection does not hold, on the record the car lives on, and returns how
    many were new. A pair naming no vehicle record is dropped: it is its owner's dangling reference,
    which its owner's reconciliation reports. Written in one order, so two runs at once wait for each
    other instead of deadlocking. `work_out=False` is `_insert_missing`'s."""

    named = sorted(set(pairs))
    added = 0
    for start in range(0, len(named), _BATCH):
        batch = named[start : start + _BATCH]
        vehicle_ids = {vehicle_id for _group_id, vehicle_id in batch}
        live = _live_records(db, vehicle_ids)
        rows = sorted({(group_id, live[vehicle_id]) for group_id, vehicle_id in batch if vehicle_id in live})
        added += _insert_missing(db, [(group_id, vehicle_id, None) for group_id, vehicle_id in rows], work_out=work_out)
    return added


def follow_merge(db: Session, *, duplicate_id: uuid.UUID, survivor_id: uuid.UUID) -> int:
    """FR-V-12: every group that knew the duplicate knows the survivor, since when it knew the
    duplicate; one that knew both keeps the survivor's row. The survivor's rows are worked out again:
    it has the duplicate's plates and readings now. Returns the rows taken off the duplicate."""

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
    list_values.refresh_list_rows(db, [survivor_id])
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


def _insert_missing(
    db: Session, rows: list[tuple[uuid.UUID, uuid.UUID, dt.datetime | None]], *, work_out: bool = True
) -> int:
    """The rows the projection does not hold, with the list's values worked out (KAN-1112). A pair it
    holds takes no lock. For a new one the car is locked before the row is written: a writer that holds
    the car and then names it here (a merge, a stock purchase) and one that wrote the row and then wants
    the car would otherwise wait for each other.

    `work_out=False` takes no lock and leaves the row «never worked out», which the list reads live: the
    fill's, which adds many cars in one transaction and works them out after, in small ones."""

    held = _held_pairs(db, rows)
    missing = [row for row in rows if (row[0], row[1]) not in held]
    if not missing:
        return 0
    cars = {vehicle_id for _group_id, vehicle_id, _known_since in missing}
    if work_out:
        list_values.lock_cars(db, cars)
    now = utcnow()
    insert = postgresql_insert if db.get_bind().dialect.name == "postgresql" else sqlite_insert
    inserted = db.execute(
        insert(GroupVehicle)
        .values(
            [
                {"id": uuid7(), "group_id": group_id, "vehicle_id": vehicle_id, "known_since": known_since or now}
                for group_id, vehicle_id, known_since in missing
            ]
        )
        .on_conflict_do_nothing(index_elements=["group_id", "vehicle_id"])
        .returning(GroupVehicle.id)
    )
    added = len(inserted.all())
    if work_out:
        list_values.refresh_list_rows(db, cars)
    return added


def _held_pairs(db: Session, rows: list[tuple[uuid.UUID, uuid.UUID, dt.datetime | None]]) -> set[Pair]:
    if not rows:
        return set()
    return {
        (group_id, vehicle_id)
        for group_id, vehicle_id in db.execute(
            select(GroupVehicle.group_id, GroupVehicle.vehicle_id).where(
                GroupVehicle.vehicle_id.in_({vehicle_id for _group_id, vehicle_id, _known_since in rows}),
                GroupVehicle.group_id.in_({group_id for group_id, _vehicle_id, _known_since in rows}),
            )
        )
    }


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


@dataclasses.dataclass(frozen=True)
class KnownRows:
    """The list rows of the cars a group knows: `rows`, an entity with `GroupVehicle`'s columns to sort
    and filter by and to join `VehicleMdm` to (`rows.vehicle_id`), and `scope`, the conditions without
    which it is not the group's, nor right today.

    `counted` is `scope` for the count: without «right today» while no row of the group is out of date.
    That condition needs the whole row; without it Postgres counts, and looks a condition up, in the
    sort's index alone, over the group's cars only (half the time at 200'000). A row that falls due
    between the two reads is counted once too often in that one answer; no page ever shows it."""

    rows: Any
    scope: tuple[ColumnElement[bool], ...]
    counted: tuple[ColumnElement[bool], ...]


def known_rows(db: Session, *, group_id: uuid.UUID) -> KnownRows:
    """KAN-1112: what the list reads, by `known_vehicles_only`'s rule of which cars. Nearly always that
    is `vehicle_group_vehicle` itself. While a car of the group is missing there or its row is out of
    date, it is that table and those few cars worked out now, joined by UNION ALL.

    **Why the scope is outside the union.** Postgres reads the stored rows through the sort's index and
    merges the live ones in only while the first arm is the bare table: with a condition of its own that
    arm is read whole and sorted (350 ms instead of 8 at 200'000 cars). A condition outside is handed
    down to both arms. The two never hold the same car: the live arm leaves out every car whose stored
    row holds, in the same statement, so a fact consumed meanwhile shows its car once."""

    today = list_values.plate_service.swiss_today()
    dealership_ids = dealership_ids_of_group(db, dealer_group_id=group_id)
    # Read before the projection, as in `known_vehicles_only`.
    in_flight = _records_named_in_pending_facts(db, group_id=group_id, dealership_ids=dealership_ids)
    of_the_group = GroupVehicle.group_id == group_id
    out_of_date = select(GroupVehicle.vehicle_id).where(of_the_group, GroupVehicle.refresh_due_on <= today)
    live: list[Select[tuple[uuid.UUID]]] = []
    if in_flight:
        live.append(select(VehicleMdm.id).where(VehicleMdm.id.in_(in_flight)))
    if not group_vehicle_fill_recorded(db):
        live += _own_rows_of(group_id=group_id, dealership_ids=dealership_ids)
    any_out_of_date = bool(db.scalar(select(out_of_date.exists())))
    if any_out_of_date:
        live.append(out_of_date)

    rows: Any = GroupVehicle
    if live:
        read_as_stored = exists().where(
            of_the_group, GroupVehicle.vehicle_id == VehicleMdm.id, list_values.holds_on(GroupVehicle, today)
        )
        named = VehicleMdm.id.in_(union(*live) if len(live) > 1 else live[0])
        worked_out_now = list_values.live_rows(group_id=group_id, of=named & ~read_as_stored, today=today)
        both = union_all(select(GroupVehicle.__table__), worked_out_now).subquery("known_rows")
        rows = aliased(GroupVehicle, both, adapt_on_names=True)
    in_the_group = rows.group_id == group_id
    scope = (in_the_group, list_values.holds_on(rows, today))
    return KnownRows(rows=rows, scope=scope, counted=scope if any_out_of_date else (in_the_group,))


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


def note_vehicles_known_to_betriebe(
    db: Session, named: Iterable[tuple[uuid.UUID, uuid.UUID]], *, work_out: bool = True
) -> int:
    """`note_vehicles_known_to_groups` for (Betrieb, record) pairs; a Betrieb that does not exist is left out."""

    rows = set(named)
    groups = dealer_group_ids_of(db, {tenant_id for tenant_id, _vehicle_id in rows})
    return note_vehicles_known_to_groups(
        db,
        {(groups[tenant_id], vehicle_id) for tenant_id, vehicle_id in rows if tenant_id in groups},
        work_out=work_out,
    )


def note_vehicles_vehicle_holds(db: Session) -> int:
    """The fill's own half: every car Vehicle's own rows name, over all groups, after moving the rows
    a merge missed. One transaction over the whole register, so it locks no car: the rows it adds are
    worked out after it (`refresh_stale_list_rows`). Returns how many cars were new to a group."""

    follow_missed_merges(db)
    added = note_vehicles_known_to_groups(
        db,
        [(group_id, vehicle_id) for group_id, vehicle_id in db.execute(
            select(VehiclePlate.group_id, VehiclePlate.vehicle_id).distinct()
        )],
        work_out=False,
    )
    for tenant, vehicle in (
        (VehicleOdometerReading.recording_tenant_id, VehicleOdometerReading.vehicle_id),
        (VehicleAccessory.recording_tenant_id, VehicleAccessory.vehicle_id),
        (VehicleStockHolding.tenant_id, VehicleStockHolding.vehicle_id),
        (VehicleConfiguration.tenant_id, VehicleConfiguration.vehicle_id),
    ):
        rows = db.execute(select(tenant, vehicle).where(vehicle.is_not(None)).distinct())
        added += note_vehicles_known_to_betriebe(
            db, [(tenant_id, vehicle_id) for tenant_id, vehicle_id in rows], work_out=False
        )
    return added


def refresh_stale_list_rows(db: Session, *, step: Callable[[], None]) -> int:
    """The fill's last part (KAN-1112): the list rows the calendar, a renamed brand, a release from before
    the values or a write that missed them left out of date, worked out again. `step` ends each batch,
    so no car stays locked for long. Returns how many cars that were."""

    cars = list_values.stale_list_rows(db)
    for start in range(0, len(cars), _BATCH):
        list_values.refresh_list_rows(db, cars[start : start + _BATCH])
        step()
    return len(cars)
