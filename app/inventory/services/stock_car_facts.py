"""KAN-1321 (UIR-02 follow-up; Anto, 22.12.2026, KAN-1205): «Treibstoff», «Getriebe» and «PS» on
the Stock list. Stock holds none of the three: they are Vehicle's facts (do not touch), asked through
`vehicle.public.stock_list_facts` as plain values (rules 2 and 3), never stored on the item and never
a join to Vehicle's tables.

- **Each read** carries the three for its page's cars (`car_facts_for_items`: one call).
- **A sort or a filter by one of them** runs on the facts of every car of the Betrieb's list, read
  once for the request (`read_stock_facts`), bound into the registry (`stock_grid.stock_item_columns`)
  the way the Kontrollschild is (KAN-1129 PR-4b, ADR-384): on Postgres the values travel as four
  array parameters joined by the item's id (`unnest`), so 5'000 cars cost one statement.

Each fact comes from the car's configuration where the item names one that holds it (a pipeline
car has nothing else, ADR-116), else from its vehicle record's catalogue variant; «PS» is the system power, else the
engine's (Anto, 24.12.2026). A car Vehicle knows none of them for shows «—»."""

import dataclasses
import uuid
from collections.abc import Sequence
from typing import Any

from sqlalchemy import Integer, String, bindparam, case, cast, func, null, select, type_coerce
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Session
from sqlalchemy.sql.selectable import FromClause

from app.inventory.models.stock_item import ReferenceCodeText, StockItem, not_deleted
from app.vehicle.public import CarListFacts, stock_list_facts

NO_FACTS = CarListFacts(fuel_type=None, transmission=None, power_ps=None)


def _facts_by_item(
    db: Session, tenant_id: uuid.UUID, items: Sequence[tuple[uuid.UUID, uuid.UUID | None, uuid.UUID | None]]
) -> dict[uuid.UUID, CarListFacts]:
    """`items` as (stock item id, configuration id, vehicle id): each fact from the configuration
    where the item names one that holds it, else from the record's catalogue variant; a car with
    none of the three is absent."""

    known = stock_list_facts(
        db,
        tenant_id=tenant_id,
        configuration_ids=[c for _, c, _ in items if c is not None],
        vehicle_ids=[v for _, c, v in items if v is not None],
    )
    facts: dict[uuid.UUID, CarListFacts] = {}
    for item_id, configuration_id, vehicle_id in items:
        configured = known.by_configuration.get(configuration_id, NO_FACTS) if configuration_id is not None else NO_FACTS
        recorded = known.by_vehicle.get(vehicle_id, NO_FACTS) if vehicle_id is not None else NO_FACTS
        # Fact by fact: the configuration's value, else the record's variant's — a bought car whose
        # configuration names no fuel shows the fuel its catalogue match knows.
        found = CarListFacts(
            fuel_type=configured.fuel_type if configured.fuel_type is not None else recorded.fuel_type,
            transmission=configured.transmission if configured.transmission is not None else recorded.transmission,
            power_ps=configured.power_ps if configured.power_ps is not None else recorded.power_ps,
        )
        if found != NO_FACTS:
            facts[item_id] = found
    return facts


def car_facts_for_items(db: Session, items: Sequence[StockItem]) -> dict[uuid.UUID, CarListFacts]:
    """The three facts of a page's cars, by stock item id (one call to Vehicle)."""

    if not items:
        return {}
    return _facts_by_item(db, items[0].tenant_id, [(i.id, i.configuration_id, i.vehicle_id) for i in items])


@dataclasses.dataclass(frozen=True)
class StockFacts:
    """The facts of every car of the Betrieb's stock list, and the three grid expressions bound to
    them: `table` is those values as a row source the list joins by the item's id (None when no car
    has a fact, or on the SQLite fast lane, where each expression is a CASE over the item's id)."""

    by_item: dict[uuid.UUID, CarListFacts]
    table: FromClause | None
    fuel_type: Any
    transmission: Any
    power_ps: Any


def _array(name: str, values: list[Any], item_type: Any) -> Any:
    return bindparam(name, values, type_=ARRAY(item_type), unique=True)


def read_stock_facts(db: Session, *, tenant_id: uuid.UUID) -> StockFacts:
    """The facts of the cars the Betrieb's stock list holds (its own items not yet out of stock),
    one call through `vehicle.public` (rule 3). At the planning size that is 5'000 cars."""

    items = db.execute(
        select(StockItem.id, StockItem.configuration_id, StockItem.vehicle_id).where(
            StockItem.tenant_id == tenant_id, StockItem.left_stock_at.is_(None), not_deleted()
        )
    ).all()
    by_item = _facts_by_item(db, tenant_id, [(row[0], row[1], row[2]) for row in items])
    if not by_item:
        # A CAST, not a bare NULL: Postgres refuses a constant in ORDER BY.
        return StockFacts(
            by_item={},
            table=None,
            fuel_type=type_coerce(cast(null(), String()), ReferenceCodeText()),
            transmission=type_coerce(cast(null(), String()), ReferenceCodeText()),
            power_ps=cast(null(), Integer()),
        )
    if db.get_bind().dialect.name != "postgresql":
        # The SQLite fast lane (never verification, ADR-011) has no arrays: each fact per car as a CASE.
        def mapped(of: str, sql_type: Any) -> Any:
            pairs = [(StockItem.id == item_id, getattr(f, of)) for item_id, f in by_item.items()]
            return type_coerce(case(*pairs, else_=None), sql_type)

        return StockFacts(
            by_item=by_item,
            table=None,
            fuel_type=mapped("fuel_type", ReferenceCodeText()),
            transmission=mapped("transmission", ReferenceCodeText()),
            power_ps=mapped("power_ps", Integer()),
        )
    ordered = sorted(by_item.items())
    table = (
        func.unnest(
            _array("stock_fact_item", [item_id for item_id, _ in ordered], PG_UUID(as_uuid=True)),
            _array("stock_fact_fuel", [f.fuel_type for _, f in ordered], String()),
            _array("stock_fact_transmission", [f.transmission for _, f in ordered], String()),
            _array("stock_fact_power", [f.power_ps for _, f in ordered], Integer()),
        )
        .table_valued("stock_item_id", "fuel_type", "transmission", "power_ps")
        .render_derived(name="stock_fact")
    )
    return StockFacts(
        by_item=by_item,
        table=table,
        fuel_type=type_coerce(table.c.fuel_type, ReferenceCodeText()),
        transmission=type_coerce(table.c.transmission, ReferenceCodeText()),
        power_ps=type_coerce(table.c.power_ps, Integer()),
    )
