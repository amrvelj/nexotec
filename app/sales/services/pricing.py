"""pricing.build_up() (WP-8 PR-3) — the single pure(-ish) server-side
derivation, base -> options -> list -> accessories -> total -> discount ->
price (FR-S's own level order), read from the FROZEN snapshot and the
line-item table, never from live stock data (ADR-041). The margin is the
one exception, because it is no price (KAN-1327, ADR-433): what the car
cost is Stock's fact, read as it is now each time an editable deal is
derived, and the margin is Stock's one formula — so the offer and the
contract show the car page's figure at the same price. A confirmed contract's
price is never derived again; its margin follows the cost until «Rechnung
anfordern» fixes it (KAN-1067, `deal_margin.py`).

KAN-67 (ADR-083): one calculation for an offer and a pending contract —
`deal` is either; both carry the same input and derived columns.
"""

import datetime as dt
from decimal import Decimal
from fractions import Fraction
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import NotFoundError, UnprocessableEntityError
from app.core.money import to_rappen
from app.inventory.public import get_stock_item_cost_basis, margin_amount
from app.sales.models.contract import SalesContract
from app.sales.models.line_item import LineItemKind, SalesLineItem
from app.sales.services.contract_deposit import require_deposit_within_payable
from app.sales.services.priced_deal import PricedDeal, line_item_owner_clause


def resolve_discount(discount_type: str | None, discount_value: Decimal | None, base_amount: Decimal) -> Decimal:
    """{type, value} -> resolvedAmount (FR-S's own discount shape). No
    discount configured is exactly `amount=0`, never None, so callers
    never have to special-case "no discount" separately from "0 discount".
    Capped at `base_amount` (KAN-190). A percentage is taken exactly and
    rounded to the Rappen by core money (KAN-824, ADR-215): half away from
    zero, so a discount of exactly half a Rappen rounds up (Anto,
    2026-11-25, option A).
    """

    if discount_type is None or discount_value is None:
        return Decimal(0)
    if discount_type == "percent":
        resolved = to_rappen(Fraction(base_amount) * Fraction(discount_value) / 100)
    else:
        resolved = discount_value
    # KAN-190: never more than the amount it is taken off, so no line and
    # no total turns negative — an amount kept from before a re-freeze made
    # the line cheaper, or a percentage over 100.
    return min(resolved, max(base_amount, Decimal(0)))


def require_discount_within(
    discount_type: str | None,
    discount_value: Decimal | None,
    base_amount: Decimal,
    **details: Any,
) -> None:
    """Refuses a discount larger than what it is taken off (KAN-1328,
    ADR-435): a percentage over 100, an amount over `base_amount`. A
    deal without a price passes 0. Called where the seller writes the
    discount, never for a stored one: a price that falls later is
    `resolve_discount`'s cap, so no deal is locked by it."""

    if discount_type is None or discount_value is None:
        return
    if discount_type == "percent":
        maximum, stated = Decimal(100), "100"
    else:
        maximum = max(base_amount, Decimal(0))
        stated = f"{maximum:.2f}"
    if discount_value <= maximum:
        return
    raise UnprocessableEntityError(
        "The discount is larger than the price it is taken off.",
        details={
            "reason": "discount_exceeds_price",
            "field": "discountValue",
            "discountType": discount_type,
            "maximum": stated,
            **details,
        },
    )


def _is_on_a_stock_car(deal: PricedDeal) -> bool:
    """A car of Stock's: the one the deal was priced on, or the pipeline car a
    manual configuration's contract got when it was signed (KAN-144). A
    `stock_item_id` on an unsigned manual deal names no car of the deal."""

    if deal.stock_item_id is None:
        return False
    return deal.vehicle_source == "stock" or (isinstance(deal, SalesContract) and deal.signed_at is not None)


def cost_basis_of(db: Session, *, deal: PricedDeal, booked_until: dt.datetime | None = None) -> Decimal | None:
    """What the deal's car cost, VAT included, as Stock has it now
    (`inventory.public.get_stock_item_cost_basis`). None for a car that is
    not from stock and for one not bought. A stock item that no longer
    resolves (the nightly reference check reports it) keeps the figure the
    deal has, so such a deal can still be edited."""

    if deal.stock_item_id is None or not _is_on_a_stock_car(deal):
        return None
    try:
        return get_stock_item_cost_basis(
            db, tenant_id=deal.tenant_id, stock_item_id=deal.stock_item_id, booked_until=booked_until
        )
    except NotFoundError:
        return deal.cost_basis


def margin_of(*, gross_price: Decimal | None, cost_basis: Decimal | None) -> Decimal | None:
    """The deal's margin by Stock's one formula: the price incl. MWST minus
    what was paid incl. VAT; None while either is not known."""

    if gross_price is None or cost_basis is None:
        return None
    return margin_amount(price=gross_price, basis=cost_basis)


def apply_margin(db: Session, *, deal: PricedDeal, booked_until: dt.datetime | None = None) -> None:
    """Sets the deal's cost basis and margin at the price it has, touching no
    price. Which deals may still take it is `deal_margin.py`'s rule. Does not
    flush or commit."""

    deal.cost_basis = cost_basis_of(db, deal=deal, booked_until=booked_until)
    deal.margin = margin_of(gross_price=deal.gross_price, cost_basis=deal.cost_basis)


def build_up(db: Session, *, deal: PricedDeal) -> dict:
    # A manual configuration's price is a plain mutable field the seller
    # types directly (no live catalogue source to freeze against, unlike
    # a stock vehicle) — see app/sales/models/offer.py's own comment on
    # manual_base_price. A stock vehicle's price comes from the FROZEN
    # snapshot only, never live stock data (ADR-041).
    if deal.vehicle_source == "manual":
        base_price = deal.manual_base_price or Decimal(0)
    else:
        snapshot = deal.vehicle_snapshot or {}
        base_price = Decimal(snapshot["basePrice"]) if snapshot.get("basePrice") is not None else Decimal(0)

    line_items = list(db.scalars(select(SalesLineItem).where(line_item_owner_clause(deal))).all())

    def _line_total(kind: LineItemKind) -> Decimal:
        return sum(
            (
                (li.unit_price * li.quantity) - (li.discount_resolved_amount or Decimal(0))
                for li in line_items
                if li.kind == kind and li.included
            ),
            Decimal(0),
        )

    options_total = _line_total(LineItemKind.FACTORY_OPTION)
    accessories_total = _line_total(LineItemKind.ACCESSORY)

    list_price = base_price + options_total
    total_before_discount = list_price + accessories_total
    discount_amount = resolve_discount(deal.discount_type, deal.discount_value, total_before_discount)
    gross_price = total_before_discount - discount_amount

    cost_basis = cost_basis_of(db, deal=deal)

    return {
        "basePrice": base_price,
        "optionsTotal": options_total,
        "listPrice": list_price,
        "accessoriesTotal": accessories_total,
        "totalBeforeDiscount": total_before_discount,
        "discountAmount": discount_amount,
        "grossPrice": gross_price,
        "costBasis": cost_basis,
        "margin": margin_of(gross_price=gross_price, cost_basis=cost_basis),
    }


def apply_build_up(db: Session, *, deal: PricedDeal, judge_discount: bool = False) -> None:
    """Materializes build_up()'s result onto the offer's or contract's own
    columns — what the grid and this row itself display. Does not commit;
    the caller (update_offer, update_contract, …) owns the transaction.
    Refuses a price that leaves a contract's deposit above «Zu bezahlen»
    (KAN-1376). `judge_discount`: the write sets the discount, so one larger
    than the price is refused as that (KAN-1328), before the deposit is judged
    against the price it would leave.
    """

    result = build_up(db, deal=deal)
    deal.base_price = result["basePrice"]
    deal.options_total = result["optionsTotal"]
    deal.list_price = result["listPrice"]
    deal.accessories_total = result["accessoriesTotal"]
    deal.total_before_discount = result["totalBeforeDiscount"]
    if judge_discount:
        require_discount_within(deal.discount_type, deal.discount_value, result["totalBeforeDiscount"])
    deal.discount_amount = result["discountAmount"]
    deal.gross_price = result["grossPrice"]
    deal.cost_basis = result["costBasis"]
    deal.margin = result["margin"]
    # WP-8 PR-5 — "Zu bezahlen" (confirmed live), recomputed here too so a
    # pricing change (a new discount) keeps payable in sync without the
    # trade-in container needing to be touched again.
    deal.payable = deal.gross_price - (deal.trade_in_value or Decimal(0))
    require_deposit_within_payable(deal)
