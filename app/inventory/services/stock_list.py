"""The Betrieb's stock grid read (KAN-461), apart from the item's writes in
`stock_item.py`: its own items not yet out of stock, the free-text search
(KAN-922: a Stammnummer or a Kontrollschild through Vehicle), the grid's
filters and sort."""

import dataclasses
import datetime as dt
import uuid
from decimal import Decimal
from typing import Any, Literal

from sqlalchemy import Select, func, or_, select
from sqlalchemy.orm import Session, with_expression

from app.core.base import utcnow
from app.core.config import get_settings
from app.core.list_query import ListQuery, filter_clauses, run_list_query
from app.core.updated_since import updated_since_clause
from app.inventory.models.stock_item import StockItem, not_deleted
from app.inventory.services.margin import GridMargin, grid_margin_expression, margin_percent_of
from app.inventory.services.stock_car_facts import StockFacts
from app.inventory.services.stock_grid import StockPlates, on_lot_for_at_least
from app.inventory.services.stock_item import AGEING_AMBER_MAX_DAYS, swiss_days_between
from app.vehicle.public import search_targets

# KAN-1205 (UIR-02): where the free text looks. «all» as ever; «vehicle» only in the car's name and
# colour — what «Kundenansicht» keeps on screen (its search finds nothing it does not show).
SearchIn = Literal["all", "vehicle"]


def _search(db: Session, q: str, *, tenant_id: uuid.UUID, group_id: uuid.UUID, search_in: SearchIn) -> Any:
    if search_in == "vehicle":
        return or_(
            StockItem.vehicle_label.icontains(q, autoescape=True),
            StockItem.exterior_colour.icontains(q, autoescape=True),
        )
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
    return or_(*matches)


def _listed(
    db: Session,
    *,
    tenant_id: uuid.UUID,
    group_id: uuid.UUID,
    q: str | None,
    search_in: SearchIn,
    updated_since: dt.datetime | None,
) -> Select[tuple[StockItem]]:
    # KAN-926: nor a deleted car, which nobody fetches by id either.
    # FR-I-12 (PR-5): a sold (invoiced) item is absent from the active
    # list — enforced here, never a 4th lifecycle_status value. Still
    # directly fetchable by id (get_stock_item_or_404 is unaffected) for
    # whoever holds a historical link to it.
    stmt = select(StockItem).where(StockItem.left_stock_at.is_(None), not_deleted())
    # KAN-1054 (FR-I-20): the incremental-sync filter. A configuration-label
    # refresh moves updated_at (services/configuration_label.py), so it counts.
    if updated_since is not None:
        stmt = stmt.where(updated_since_clause(StockItem.updated_at, updated_since))
    if q:
        stmt = stmt.where(_search(db, q, tenant_id=tenant_id, group_id=group_id, search_in=search_in))
    return stmt


def _joined_facts(stmt: Select, facts: StockFacts) -> Select:
    if facts.table is None:
        return stmt
    return stmt.outerjoin(facts.table, facts.table.c.stock_item_id == StockItem.id)


def list_stock_items(
    db: Session,
    *,
    tenant_id: uuid.UUID,
    group_id: uuid.UUID,
    q: str | None,
    query: ListQuery,
    updated_since: dt.datetime | None = None,
    plates: StockPlates | None = None,
    search_in: SearchIn = "all",
    margin: GridMargin | None = None,
    facts: StockFacts | None = None,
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
    the next page's cursor reads.

    KAN-1322: `margin` is the Betrieb's margin expression a request sorting or filtering by «Marge»
    was bound to (`stock_grid.stock_item_columns`); each row carries it as `grid_margin`, which the
    next page's cursor reads.

    KAN-1321: `facts` are the Betrieb's cars' «Treibstoff», «Getriebe» and «PS», Vehicle's answer a
    request sorting or filtering by one of them was bound to (`stock_car_facts.read_stock_facts`);
    the list joins them by the item's id and each row carries them as `grid_*`, which the next
    page's cursor reads."""

    stmt = _listed(db, tenant_id=tenant_id, group_id=group_id, q=q, search_in=search_in, updated_since=updated_since)
    if plates is not None:
        if plates.table is not None:
            stmt = stmt.outerjoin(plates.table, plates.table.c.vehicle_id == StockItem.vehicle_id)
        stmt = stmt.options(with_expression(StockItem.grid_plate, plates.column))  # type: ignore[attr-defined]
    if margin is not None:
        stmt = stmt.options(with_expression(StockItem.grid_margin, margin.margin))  # type: ignore[attr-defined]
    if facts is not None:
        stmt = _joined_facts(stmt, facts).options(
            with_expression(StockItem.grid_fuel_type, facts.fuel_type),  # type: ignore[attr-defined]
            with_expression(StockItem.grid_transmission, facts.transmission),  # type: ignore[attr-defined]
            with_expression(StockItem.grid_power_ps, facts.power_ps),  # type: ignore[attr-defined]
        )
    return run_list_query(
        db,
        stmt,
        model=StockItem,
        scope=[StockItem.tenant_id == tenant_id],
        query=query,
        count_threshold=get_settings().count_exact_threshold,
    )


_CENT = Decimal("0.01")


@dataclasses.dataclass(frozen=True)
class StockFigures:
    """The key figures above the stock list (KAN-1205, UIR-02; Anto, 22.12.2026, answer 4 «A»):
    over the cars the list shows with its search and filters, never a page of them."""

    vehicles: int
    stock_value: Decimal
    """«Lagerwert»: the sum of purchase prices (a car not bought counts nothing)."""
    prices: Decimal
    """«Preise»: the sum of sale prices (`effective_price`; a car without one counts nothing)."""
    average_days_in_stock: int | None
    """«Ø Tage»: whole days on the lot, averaged over the cars in stock; None when none is."""
    over_red_days: int
    """«Über 120 T.»: the cars on the lot longer than the amber bucket (PRD-Stock's red, from day 121)."""
    margin: Decimal | None = None
    """KAN-1322 «Marge»: the sum of the cars' margins (each as its row shows it; a car without one
    counts nothing); None when no car has one."""
    margin_percent: Decimal | None = None
    """The summed margin in percent of the same cars' sale prices (incl. MWST), to one decimal."""


def stock_figures(
    db: Session,
    *,
    tenant_id: uuid.UUID,
    group_id: uuid.UUID,
    q: str | None,
    query: ListQuery,
    plates: StockPlates | None = None,
    search_in: SearchIn = "all",
    vat_rate: Decimal | None = None,
    facts: StockFacts | None = None,
) -> StockFigures:
    """The list's own search and filters (`list_stock_items`), summed instead of paged. KAN-1322: the
    margin is summed with the Betrieb's `vat_rate` (`margin.grid_margin_expression`)."""

    listed = _listed(db, tenant_id=tenant_id, group_id=group_id, q=q, search_in=search_in, updated_since=None)
    if plates is not None and plates.table is not None:
        listed = listed.outerjoin(plates.table, plates.table.c.vehicle_id == StockItem.vehicle_id)
    if facts is not None:
        listed = _joined_facts(listed, facts)
    conditions = [StockItem.tenant_id == tenant_id, *filter_clauses(query.filters)]
    rows = listed.where(*conditions).with_only_columns(StockItem.id).subquery()
    now = utcnow()
    margin = grid_margin_expression(vat_rate)
    sums = db.execute(
        select(
            func.count(StockItem.id),
            func.coalesce(func.sum(StockItem.purchase_price), 0),
            func.coalesce(func.sum(StockItem.effective_price), 0),
            func.count(StockItem.id).filter(on_lot_for_at_least(AGEING_AMBER_MAX_DAYS + 1, now)),
            func.sum(margin.margin),
            func.sum(margin.price),
        ).where(StockItem.id.in_(select(rows.c.id)))
    ).one()
    margin_sum = Decimal(sums[4]).quantize(_CENT) if sums[4] is not None else None
    # KAN-1319: each car's Standtage count from its purchase date where one is recorded, as the
    # column and `compute_days_in_stock` do (`StockItem.grid_on_lot_since`).
    arrivals = db.scalars(
        select(StockItem.grid_on_lot_since).where(  # type: ignore[attr-defined]
            StockItem.id.in_(select(rows.c.id)), StockItem.in_stock_at.is_not(None)
        )
    ).all()
    days = [swiss_days_between(arrived, now) for arrived in arrivals if arrived is not None]
    return StockFigures(
        vehicles=sums[0],
        stock_value=Decimal(sums[1]).quantize(_CENT),
        prices=Decimal(sums[2]).quantize(_CENT),
        average_days_in_stock=round(sum(days) / len(days)) if days else None,
        over_red_days=sums[3],
        margin=margin_sum,
        margin_percent=margin_percent_of(margin_sum, Decimal(sums[5]) if sums[5] is not None else None),
    )
