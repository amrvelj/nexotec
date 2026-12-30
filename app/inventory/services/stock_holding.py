"""KAN-1263 — «is this car already in the Betrieb's stock?» (Anto's ruling 5,
22.12.2026): every car of the Betrieb that has not left stock counts —
pipeline or in stock, bought or not. The take-in asks it before a car is
taken in, and the create asks it whatever the client sent, so a car is never
taken in twice.

A car is told by an identifier in full, never by a fragment: its VIN (on the
item, on its vehicle-mdm record, or only on its configuration — a pipeline
car's, ADR-116), its Stammnummer, its current Kontrollschild in the group's
register, or its vehicle-mdm record. What Stock does not hold itself, Vehicle
names (`vehicle.public.search_targets` / `vin_targets`, ids only; rule 2).

KAN-1558 (ADR-503): four paths ask it, each under `lock_vin` — the
create, «Konfiguration zuordnen», a VIN typed on the configuration a stock car
holds (`configuration_vin.py`) and a purchase booked with a typed VIN
(`pipeline.promote_and_flush`). A path that also takes the configuration's lock
(`stock_item._lock_configuration`) takes that one **first**: the
configuration's VIN is then read as it stands, and no two paths wait for each
other. What a contract's confirmation takes in is not asked: one valuation may
back several contracts (Anto, KAN-101), so one trade-in may be in pipeline
twice; its purchase asks only for the VIN on another item, as before. «VIN
korrigieren» on a bought car asks `held_with_vin` too, under `lock_vin`
alone and only after Vehicle's own step has committed
(`stock_vin_correction.py`, KAN-1802).
"""

import hashlib
import uuid
from collections.abc import Collection, Iterable

from sqlalchemy import ColumnElement, or_, select, text
from sqlalchemy.orm import Session

from app.core.errors import ConflictError
from app.core.validators import is_valid_vin, normalise_vin
from app.inventory.models.stock_item import StockItem, not_deleted
from app.vehicle.public import resolve_merged_vehicle_id, search_targets, vin_targets


def _held(
    db: Session,
    *,
    tenant_id: uuid.UUID,
    vin: str | None,
    vehicle_ids: Collection[uuid.UUID],
    configuration_ids: Collection[uuid.UUID],
    excluding_configuration_id: uuid.UUID | None = None,
    excluding_item_id: uuid.UUID | None = None,
) -> list[StockItem]:
    matches: list[ColumnElement[bool]] = []
    if vin is not None:
        matches.append(StockItem.vin == vin)
    if vehicle_ids:
        matches.append(StockItem.vehicle_id.in_(vehicle_ids))
    configuration_ids = {c for c in configuration_ids if c != excluding_configuration_id}
    if configuration_ids:
        matches.append(StockItem.configuration_id.in_(configuration_ids))
    if not matches:
        return []
    held = select(StockItem).where(
        StockItem.tenant_id == tenant_id, StockItem.left_stock_at.is_(None), not_deleted(), or_(*matches)
    )
    if excluding_item_id is not None:
        held = held.where(StockItem.id != excluding_item_id)
    return list(db.scalars(held.order_by(StockItem.created_at, StockItem.id)).all())


def held_in_stock(
    db: Session,
    *,
    tenant_id: uuid.UUID,
    group_id: uuid.UUID,
    query: str | None = None,
    vehicle_ids: Iterable[uuid.UUID] = (),
) -> list[StockItem]:
    """The Betrieb's stock items that have not left stock and are the car
    named — oldest first; empty when none is, when the identifier is only
    part of one, and for any car of another Betrieb (`tenant_id` and
    `group_id` come from the token).

    `query` counts only as a whole VIN, Stammnummer or Kontrollschild (in the
    spellings Vehicle reads); `vehicle_ids` are vehicle-mdm records, each
    followed to its merge survivor. Reads only."""

    vin: str | None = None
    named_vehicles: set[uuid.UUID] = set()
    named_configurations: set[uuid.UUID] = set()
    if query is not None and query.strip():
        typed_vin = normalise_vin(query)
        if is_valid_vin(typed_vin):
            vin = typed_vin
        targets = search_targets(db, query, tenant_id=tenant_id, group_id=group_id)
        named_vehicles |= targets.vehicle_ids
        named_configurations |= targets.configuration_ids
    for vehicle_id in set(vehicle_ids):
        named_vehicles |= {vehicle_id, resolve_merged_vehicle_id(db, vehicle_id)}
    return _held(
        db, tenant_id=tenant_id, vin=vin, vehicle_ids=named_vehicles, configuration_ids=named_configurations
    )


def held_with_vin(
    db: Session,
    *,
    tenant_id: uuid.UUID,
    vin: str,
    excluding_configuration_id: uuid.UUID | None = None,
    excluding_item_id: uuid.UUID | None = None,
) -> StockItem | None:
    """The oldest item of the Betrieb, not out of stock, that is the car with
    this ISO VIN (in the one spelling): by the item's VIN, by its record, or by
    its configuration's VIN alone. For a write, which holds the VIN and no
    group. `excluding_configuration_id` leaves out the configuration being
    taken in itself — another item holding that one is the create's own 409
    (`configuration_held_by_stock_item`); `excluding_item_id` (KAN-1558) the
    stock car the VIN is for, which may carry it already. None for anything
    that is no ISO VIN."""

    if not is_valid_vin(vin):
        return None
    targets = vin_targets(db, vin, tenant_id=tenant_id)
    held = _held(
        db,
        tenant_id=tenant_id,
        vin=vin,
        vehicle_ids=targets.vehicle_ids,
        configuration_ids=targets.configuration_ids,
        excluding_configuration_id=excluding_configuration_id,
        excluding_item_id=excluding_item_id,
    )
    return held[0] if held else None


def vin_already_in_stock(held_by: StockItem) -> ConflictError:
    """The one refusal for a second item with a VIN already in stock —
    `reason` for the UI to localise, the holder so it can link to it."""

    return ConflictError(
        f"This VIN is already in stock as {held_by.stock_number}.",
        details={
            "reason": "vin_already_in_stock",
            "stockItemId": str(held_by.id),
            "stockNumber": held_by.stock_number,
        },
    )


def lock_vin(db: Session, *, tenant_id: uuid.UUID, vin: str) -> None:
    """pg_advisory_xact_lock on (tenant, VIN), released by the transaction's
    end — the idiom of `stock_item._lock_configuration`, which a path needing
    both takes first (KAN-1558). Taken before asking whether the car is
    already held, so a second writer naming the same car waits and then sees
    the first's item. A no-op on SQLite."""

    if db.get_bind().dialect.name != "postgresql":
        return
    digest = hashlib.sha256(f"inventory.stock_vin:{tenant_id}:{vin}".encode()).digest()
    key = int.from_bytes(digest[:8], "big", signed=True)
    db.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": key})


def refuse_car_already_held(
    db: Session,
    *,
    tenant_id: uuid.UUID,
    vin: str | None,
    configuration_vin: str | None,
    configuration_id: uuid.UUID | None,
    item_id: uuid.UUID | None = None,
) -> None:
    """The check of the four paths of the module's docstring (Anto's ruling 5):
    409 `vin_already_in_stock`, naming the holder, when another car the Betrieb
    holds is that one — whatever the client sent. `item_id` is the stock car
    the VIN is for; the create has none yet. The car's VIN is the one sent, else its
    configuration's when that is an ISO VIN; a chassis number that is none is
    not used (unique only with its make, KAN-535), and without either there is
    nothing to tell the car by.

    The configuration's VIN is only checked, never copied onto the item: it
    lives on the configuration, where it is corrected (KAN-575). So no unique
    index tells two such cars apart — their writers run one after the other
    under `lock_vin`."""

    car_vin = vin
    if car_vin is None and configuration_vin is not None and is_valid_vin(normalise_vin(configuration_vin)):
        car_vin = normalise_vin(configuration_vin)
    if car_vin is None:
        return
    lock_vin(db, tenant_id=tenant_id, vin=car_vin)
    held_by = held_with_vin(
        db, tenant_id=tenant_id, vin=car_vin, excluding_configuration_id=configuration_id, excluding_item_id=item_id
    )
    if held_by is not None:
        raise vin_already_in_stock(held_by)
