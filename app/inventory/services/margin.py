"""The car's cost basis and margin on the car page (KAN-1265 PR 4; ADR-254, ADR-291 (1), (2) and
(4); Anto, 22.12.2026: the car page shows the margin without VAT, as the design board and ADR-291
say).

- **Cost basis** (ADR-254): the Einstandspreis (`purchase_price`, stored as typed: net from a
  supplier who charges VAT, paid from anyone else, ADR-380 (3)) plus every Wagenbuch `landed_cost`
  line, less the fiktiver Vorsteuerabzug (`notional_input_tax_amount`, stored positive: a credit).
  Only for a car whose purchase is booked; None otherwise — never a guessed figure.
- **Margin** (ADR-291 (1)–(2)): the sale price without VAT minus the cost basis. The sale price is
  gross, CHF incl. MWST (ADR-057); its VAT is the one the printed document shows for it
  (`app.core.money.included_vat`, ADR-215), so the price without VAT here is the document's. It is
  computed here and nowhere else (ADR-291 (4)): no screen works it out, and it is never returned
  but as the margin — there is no «price without VAT» field.
- **The VAT rate is the Betrieb's one `vat_rate`** (as the purchase booking reads it). ADR-287's
  rate per date (KAN-1011) is not built: a sale after a rate change is judged at today's rate.
  No rate set, no margin — never a guessed rate; the cost basis still shows.
- **Margin in percent** of the price without VAT, to one decimal (half away from zero), computed
  here too, so the screen never divides.

- **The Stock grid's «Marge»** (KAN-1322) sorts, filters and sums the same figure in SQL
  (`grid_margin_expression`): each step of `margin_at` and `cost_basis` as a column expression,
  rounded where they round (Postgres' `round` on numeric is half away from zero, as `to_rappen`),
  so a sort, a filter bound and a total see exactly the CHF the row shows.

Sales keeps its own margin, on the gross price, for offers and contracts until Anto's finance
specification moves them (`app.sales.services.pricing`; KAN-1043): this module is the car page's.
"""

from __future__ import annotations

import dataclasses
import uuid
from decimal import Decimal
from fractions import Fraction

from sqlalchemy import DECIMAL, ColumnElement, and_, case, cast, func, literal, null, select, type_coerce
from sqlalchemy.orm import Session

from app.core.errors import NotFoundError
from app.core.money import included_vat, round_to, to_rappen
from app.inventory.models.stock_item import StockItem
from app.inventory.models.stock_item_ledger import LedgerCategory, StockItemLedger
from app.inventory.services.ledger import landed_cost_totals
from app.platform.public import get_dealership_or_404

_ONE_DECIMAL = Decimal("0.1")


@dataclasses.dataclass(frozen=True)
class CarMargin:
    """What the car page shows below the price: each None while it is not known."""

    cost_basis: Decimal | None
    margin: Decimal | None
    margin_percent: Decimal | None


def cost_basis(
    *, purchase_price: Decimal | None, landed_cost_total: Decimal, notional_input_tax_amount: Decimal | None
) -> Decimal | None:
    """ADR-254's cost basis, or None for a car not bought (`purchase_price` None: never booked, or
    stornoed — a hand-booked landed cost a storno keeps is no cost basis on its own)."""

    if purchase_price is None:
        return None
    return to_rappen(purchase_price + landed_cost_total - (notional_input_tax_amount or Decimal(0)))


def margin_at(*, price: Decimal | None, basis: Decimal | None, vat_rate: Decimal | None) -> CarMargin:
    """ADR-291's margin of selling at `price` (gross, incl. MWST) a car that cost `basis`."""

    if basis is None or price is None or price <= 0 or vat_rate is None:
        return CarMargin(cost_basis=basis, margin=None, margin_percent=None)
    # ADR-291 (4): the one place a figure without VAT is worked out, and only for the margin.
    without_vat = price - included_vat(price, vat_rate)
    margin = to_rappen(without_vat - basis)
    return CarMargin(cost_basis=basis, margin=margin, margin_percent=margin_percent_of(margin, without_vat))


def _bases(db: Session, items: list[StockItem]) -> tuple[dict[uuid.UUID, Decimal | None], Decimal | None]:
    """Each car's cost basis, by stock item id, and the Betrieb's VAT rate: one query for the
    page's landed costs, one read of the Betrieb, and neither when no car is bought. The items are
    one Betrieb's (every caller reads them under the token's tenant)."""

    bought = [item for item in items if item.purchase_price is not None]
    if not bought:
        return dict.fromkeys((item.id for item in items), None), None
    tenant_id = bought[0].tenant_id
    landed = landed_cost_totals(db, tenant_id=tenant_id, stock_item_ids=[item.id for item in bought])
    bases = {
        item.id: cost_basis(
            purchase_price=item.purchase_price,
            landed_cost_total=landed.get(item.id, Decimal(0)),
            notional_input_tax_amount=item.notional_input_tax_amount,
        )
        for item in items
    }
    # A token's tenant is a Betrieb; should its row be missing, the read still answers — with no
    # rate known, so no margin (never a guessed rate), and the cost basis as it is.
    return bases, betrieb_vat_rate(db, tenant_id)


def car_margins(db: Session, items: list[StockItem]) -> dict[uuid.UUID, CarMargin]:
    """The cost basis and the margin at each car's sale price (`effective_price`), by stock item id."""

    bases, vat_rate = _bases(db, items)
    return {item.id: margin_at(price=item.effective_price, basis=bases[item.id], vat_rate=vat_rate) for item in items}


def car_margin_at(db: Session, item: StockItem, *, price: Decimal) -> CarMargin:
    """The price card's preview: the margin the car would make at a typed `price` (gross)."""

    bases, vat_rate = _bases(db, [item])
    return margin_at(price=price, basis=bases[item.id], vat_rate=vat_rate)


def betrieb_vat_rate(db: Session, tenant_id: uuid.UUID) -> Decimal | None:
    """The Betrieb's one VAT rate, as the read's margin takes it; None when none is set (or the row
    is missing): then no margin, never a guessed rate."""

    try:
        return get_dealership_or_404(db, tenant_id).vat_rate
    except NotFoundError:
        return None


@dataclasses.dataclass(frozen=True)
class GridMargin:
    """The SQL twins of `margin_at` over a stock row: `margin` (CHF, NULL where the read's margin is
    None) and `price_without_vat` (NULL on the same rows), which the totals' percent divides by."""

    margin: ColumnElement[Decimal]
    price_without_vat: ColumnElement[Decimal]


def grid_margin_expression(vat_rate: Decimal | None) -> GridMargin:
    """KAN-1322: the read's margin as a column expression over `StockItem`, for the Betrieb's
    `vat_rate` (one value per request): the Wagenbuch's landed costs as a correlated sum of the
    car's own ledger lines (the same context, its own tenant), the VAT included in the gross price
    to the Rappen (`included_vat`: price × rate / (100 + rate), half away from zero), the margin
    to the Rappen. NULL exactly where `margin_at` answers None: not bought, no or no positive price,
    no rate."""

    if vat_rate is None:
        empty: ColumnElement[Decimal] = cast(null(), DECIMAL(12, 2))
        return GridMargin(margin=empty, price_without_vat=empty)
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
    rate: ColumnElement[Decimal] = literal(vat_rate, DECIMAL(5, 2))
    without_vat = price - func.round(price * rate / (100 + rate), 2)
    basis = StockItem.purchase_price + landed - func.coalesce(StockItem.notional_input_tax_amount, 0)
    known = and_(StockItem.purchase_price.is_not(None), price.is_not(None), price > 0)
    return GridMargin(
        margin=type_coerce(case((known, func.round(without_vat - basis, 2)), else_=null()), DECIMAL(12, 2)),
        price_without_vat=type_coerce(case((known, without_vat), else_=null()), DECIMAL(12, 2)),
    )


def margin_percent_of(margin: Decimal | None, price_without_vat: Decimal | None) -> Decimal | None:
    """A margin in percent of the price without VAT, to one decimal as `margin_at` gives it; None
    without a margin or without a positive price."""

    if margin is None or price_without_vat is None or price_without_vat <= 0:
        return None
    return round_to(Fraction(margin) / Fraction(price_without_vat) * 100, _ONE_DECIMAL).quantize(_ONE_DECIMAL)
