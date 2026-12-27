"""A car's cost basis and its margin: the one formula (KAN-1327; Anto, 24.12.2026; ADR-291 (8),
which changes ADR-254 for the margin; ADR-433). The car page, the Stock list and its key
figures, the car's Verlauf, and Sales' offer, contract and list all read it from here — Sales through
`inventory.public` (`get_stock_item_cost_basis`, `margin_amount`) — so one car at one price has one
margin on every screen.

- **Cost basis** («Kostenbasis»): what was paid for the car, VAT included. The Einstandspreis
  (`purchase_price`, stored as typed): from a supplier who charges VAT it is stored without it
  (ADR-380 (3)), so it counts with its VAT, to the Rappen; from anyone else it is the price paid.
  Plus every Wagenbuch `landed_cost` line, as booked. The fiktiver Vorsteuerabzug does not lower it:
  it stays a fact of the purchase. Only for a car whose purchase is booked; None otherwise.
- **Margin**: the sale price, gross CHF incl. MWST (ADR-057), minus the cost basis. In percent of
  that sale price, to one decimal (half away from zero). No screen works either out.
- **The VAT of a purchase** is taken at the Betrieb's one `vat_rate`; the rate the supplier charged is
  not stored, and ADR-287's rate per date (KAN-1011) is not built. Only a VAT-charging supplier's car
  needs it: with no rate set such a car has no cost basis and no margin — never a guessed rate, never
  a basis without its VAT. A known limit until KAN-1011: a changed `vat_rate` moves such a car's figure
  here at once and states no fact, so its open deals and followed contracts take it at their next edit
  or cost fact, or at «Rechnung anfordern» (Sales' `deal_margin.py`).
- **The Stock grid's «Marge»** (KAN-1322) sorts, filters and sums the same figure in SQL
  (`grid_margin_expression`): each step of `cost_basis` and `margin_at` as a column expression,
  rounded where they round (Postgres' `round` on numeric is half away from zero, as `to_rappen`),
  so a sort, a filter bound and a total see exactly the CHF the row shows.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import uuid
from decimal import Decimal
from fractions import Fraction

from sqlalchemy import DECIMAL, ColumnElement, and_, case, func, literal, null, select, type_coerce
from sqlalchemy.orm import Session

from app.core.errors import NotFoundError
from app.core.money import Price, PriceEntry, round_to, to_rappen
from app.inventory.models.stock_item import StockItem
from app.inventory.models.stock_item_ledger import LedgerCategory, StockItemLedger
from app.inventory.services.ledger import landed_cost_totals
from app.inventory.services.stock_item import get_stock_item_or_404
from app.platform.public import get_dealership_or_404

_ONE_DECIMAL = Decimal("0.1")


@dataclasses.dataclass(frozen=True)
class CarMargin:
    """What the car page shows below the price: each None while it is not known."""

    cost_basis: Decimal | None
    margin: Decimal | None
    margin_percent: Decimal | None
    # KAN-1265 PR 14b-1 (ruling yy): the «Nebenkosten» the cost basis adds — the car's `landed_cost` lines as
    # booked, from the same query; None for a car not bought, as its cost basis. Only `car_margins` fills it.
    landed_cost_total: Decimal | None = None


def cost_basis(
    *,
    purchase_price: Decimal | None,
    supplier_charges_vat: bool | None,
    landed_cost_total: Decimal,
    vat_rate: Decimal | None,
) -> Decimal | None:
    """What was paid for the car, VAT included. None for a car not bought (`purchase_price` None:
    never booked, or stornoed — a hand-booked landed cost a storno keeps is no cost basis on its
    own), and for a VAT-charging supplier's car while the Betrieb has no VAT rate."""

    if purchase_price is None:
        return None
    paid = purchase_price
    if supplier_charges_vat:
        if vat_rate is None:
            return None
        paid = to_rappen(Price(purchase_price, PriceEntry.NET, vat_rate).gross)
    return to_rappen(paid + landed_cost_total)


def margin_amount(*, price: Decimal, basis: Decimal) -> Decimal:
    """The margin of selling at `price` (gross, incl. MWST) a car that cost `basis`."""

    return to_rappen(price - basis)


def margin_at(*, price: Decimal | None, basis: Decimal | None) -> CarMargin:
    """The margin at a sale price, with its percent; no margin without a price or a cost basis."""

    if basis is None or price is None or price <= 0:
        return CarMargin(cost_basis=basis, margin=None, margin_percent=None)
    margin = margin_amount(price=price, basis=basis)
    return CarMargin(cost_basis=basis, margin=margin, margin_percent=margin_percent_of(margin, price))


def _landed_and_bases(
    db: Session, items: list[StockItem], *, booked_until: dt.datetime | None = None
) -> tuple[dict[uuid.UUID, Decimal | None], dict[uuid.UUID, Decimal | None]]:
    """Each bought car's landed costs and each car's cost basis, by stock item id (None for a car not
    bought): one query for the page's landed costs and none when no car is bought; one read of the
    Betrieb's VAT rate, only when a VAT-charging supplier's car is among them. The items are one
    Betrieb's (every caller reads them under the token's tenant)."""

    bought = [item for item in items if item.purchase_price is not None]
    if not bought:
        nothing: dict[uuid.UUID, Decimal | None] = dict.fromkeys((item.id for item in items), None)
        return nothing, dict(nothing)
    tenant_id = bought[0].tenant_id
    totals = landed_cost_totals(
        db, tenant_id=tenant_id, stock_item_ids=[item.id for item in bought], booked_until=booked_until
    )
    landed: dict[uuid.UUID, Decimal | None] = {
        item.id: to_rappen(totals.get(item.id, Decimal(0))) if item.purchase_price is not None else None
        for item in items
    }
    vat_rate = betrieb_vat_rate(db, tenant_id) if any(item.supplier_is_vat_registered for item in bought) else None
    bases = {
        item.id: cost_basis(
            purchase_price=item.purchase_price,
            supplier_charges_vat=item.supplier_is_vat_registered,
            landed_cost_total=landed[item.id] or Decimal(0),
            vat_rate=vat_rate,
        )
        for item in items
    }
    return landed, bases


def _bases(
    db: Session, items: list[StockItem], *, booked_until: dt.datetime | None = None
) -> dict[uuid.UUID, Decimal | None]:
    """Each car's cost basis, by stock item id (`_landed_and_bases`)."""

    return _landed_and_bases(db, items, booked_until=booked_until)[1]


def get_stock_item_cost_basis(
    db: Session, *, tenant_id: uuid.UUID, stock_item_id: uuid.UUID, booked_until: dt.datetime | None = None
) -> Decimal | None:
    """The car's cost basis as it is now, for Sales' margin (through `inventory.public`); None while it
    is not known. With `booked_until`, without the Nebenkosten booked after that moment (KAN-1067:
    the cost as it stood when an invoice was requested). A private figure (ADR-029). 404 for a car
    that is not the Betrieb's."""

    item = get_stock_item_or_404(db, tenant_id, stock_item_id)
    return _bases(db, [item], booked_until=booked_until)[item.id]


def car_margins(db: Session, items: list[StockItem]) -> dict[uuid.UUID, CarMargin]:
    """The cost basis, the margin at each car's sale price (`effective_price`) and the landed costs the
    basis adds, by stock item id."""

    landed, bases = _landed_and_bases(db, items)
    return {
        item.id: dataclasses.replace(
            margin_at(price=item.effective_price, basis=bases[item.id]), landed_cost_total=landed[item.id]
        )
        for item in items
    }


def car_margin_at(db: Session, item: StockItem, *, price: Decimal) -> CarMargin:
    """The price card's preview: the margin the car would make at a typed `price` (gross)."""

    return margin_at(price=price, basis=_bases(db, [item])[item.id])


def betrieb_vat_rate(db: Session, tenant_id: uuid.UUID) -> Decimal | None:
    """The Betrieb's one VAT rate, as the cost basis takes it; None when none is set (or the row is
    missing): then a VAT-charging supplier's car has no cost basis, never a guessed rate."""

    try:
        return get_dealership_or_404(db, tenant_id).vat_rate
    except NotFoundError:
        return None


@dataclasses.dataclass(frozen=True)
class GridMargin:
    """The SQL twins of `margin_at` over a stock row: `margin` (CHF, NULL where the read's margin is
    None) and `price`, the sale price (NULL on the same rows), which the totals' percent divides by."""

    margin: ColumnElement[Decimal]
    price: ColumnElement[Decimal]


def grid_margin_expression(vat_rate: Decimal | None) -> GridMargin:
    """KAN-1322: the read's margin as a column expression over `StockItem`, for the Betrieb's
    `vat_rate` (one value per request): the price paid with its VAT to the Rappen where the supplier
    charges VAT (`cost_basis`), the Wagenbuch's landed costs as a correlated sum of the car's own
    ledger lines (the same context, its own tenant), the margin to the Rappen. NULL exactly where
    `margin_at` answers no margin: not bought, no or no positive price, a VAT-charging supplier's car
    without a rate."""

    landed = (
        select(func.coalesce(func.sum(StockItemLedger.amount), 0))
        .where(
            StockItemLedger.tenant_id == StockItem.tenant_id,
            StockItemLedger.stock_item_id == StockItem.id,
            StockItemLedger.category == LedgerCategory.LANDED_COST,
        )
        .correlate(StockItem)
        .scalar_subquery()
    )
    price = StockItem.effective_price
    charges_vat = StockItem.supplier_is_vat_registered.is_(True)
    # One plus the rate, an exact four-decimal factor, so nothing is rounded before `round`.
    with_vat: ColumnElement[Decimal] = (
        func.round(StockItem.purchase_price * literal(1 + vat_rate / 100, DECIMAL(5, 4)), 2)
        if vat_rate is not None
        else type_coerce(null(), DECIMAL(12, 2))
    )
    basis = case((charges_vat, with_vat), else_=StockItem.purchase_price) + landed
    known = and_(basis.is_not(None), price.is_not(None), price > 0)
    return GridMargin(
        margin=type_coerce(case((known, func.round(price - basis, 2)), else_=null()), DECIMAL(12, 2)),
        price=type_coerce(case((known, price), else_=null()), DECIMAL(12, 2)),
    )


def margin_percent_of(margin: Decimal | None, price: Decimal | None) -> Decimal | None:
    """A margin in percent of the sale price (gross, incl. MWST), to one decimal; None without a
    margin or without a positive price."""

    if margin is None or price is None or price <= 0:
        return None
    return round_to(Fraction(margin) / Fraction(price) * 100, _ONE_DECIMAL).quantize(_ONE_DECIMAL)
