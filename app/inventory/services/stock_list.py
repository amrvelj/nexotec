"""The Betrieb's stock grid read (KAN-461), apart from the item's writes in
`stock_item.py`: its own items not yet out of stock, the free-text search
(KAN-922: a Stammnummer or a Kontrollschild through Vehicle), the grid's
filters and sort."""

import datetime as dt
import uuid

from sqlalchemy import or_, select
from sqlalchemy.orm import Session, with_expression

from app.core.config import get_settings
from app.core.list_query import ListQuery, run_list_query
from app.core.updated_since import updated_since_clause
from app.inventory.models.stock_item import StockItem
from app.inventory.services.stock_grid import StockPlates
from app.vehicle.public import search_targets


def list_stock_items(
    db: Session,
    *,
    tenant_id: uuid.UUID,
    group_id: uuid.UUID,
    q: str | None,
    query: ListQuery,
    updated_since: dt.datetime | None = None,
    plates: StockPlates | None = None,
) -> tuple[list[StockItem], str | None, int, bool]:
    """The Betrieb's stock grid: its own items not yet out of stock, the
    free-text search, and the grid's filters and sort over the column
    registry (KAN-461, `services/stock_grid.py`).

    The search matches the stock number, the VIN and the car's name, and
    (KAN-922) a Stammnummer or a Kontrollschild, which Stock does not hold,
    and (KAN-1263) a whole VIN a pipeline car holds only on its configuration:
    Vehicle names the records and configurations they belong to
    (`vehicle.public.search_targets`, ids only) and the item matches by its
    `vehicle_id` or `configuration_id`.

    KAN-1129 PR-4b: `plates` is what a request sorting or filtering by the Kontrollschild was bound
    to (`stock_grid.read_stock_plates`); the list joins those values by `vehicle_id` — Vehicle's
    answer, never Vehicle's table (rule 2) — and each row carries its plate as `grid_plate`, which
    the next page's cursor reads."""

    # FR-I-12 (PR-5): a sold (invoiced) item is absent from the active
    # list — enforced here, never a 4th lifecycle_status value. Still
    # directly fetchable by id (get_stock_item_or_404 is unaffected) for
    # whoever holds a historical link to it.
    stmt = select(StockItem).where(StockItem.left_stock_at.is_(None))
    # KAN-1054 (FR-I-20): the incremental-sync filter. A configuration-label
    # refresh moves updated_at (services/configuration_label.py), so it counts.
    if updated_since is not None:
        stmt = stmt.where(updated_since_clause(StockItem.updated_at, updated_since))
    if q:
        targets = search_targets(db, q, tenant_id=tenant_id, group_id=group_id)
        matches = [
            StockItem.stock_number.icontains(q, autoescape=True),
            StockItem.vin.icontains(q, autoescape=True),
            StockItem.vehicle_label.icontains(q, autoescape=True),
        ]
        if targets.vehicle_ids:
            matches.append(StockItem.vehicle_id.in_(targets.vehicle_ids))
        if targets.configuration_ids:
            matches.append(StockItem.configuration_id.in_(targets.configuration_ids))
        stmt = stmt.where(or_(*matches))
    if plates is not None:
        if plates.table is not None:
            stmt = stmt.outerjoin(plates.table, plates.table.c.vehicle_id == StockItem.vehicle_id)
        stmt = stmt.options(with_expression(StockItem.grid_plate, plates.column))  # type: ignore[attr-defined]
    return run_list_query(
        db,
        stmt,
        model=StockItem,
        scope=[StockItem.tenant_id == tenant_id],
        query=query,
        count_threshold=get_settings().count_exact_threshold,
    )
