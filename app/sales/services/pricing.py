"""pricing.build_up() (WP-8 PR-3) — the single pure(-ish) server-side
derivation, base -> options -> list -> accessories -> total -> discount ->
price (FR-S's own level order), read from the FROZEN snapshot and the
line-item table, never from live stock data (ADR-041).

KAN-67 (ADR-083): one calculation for an offer and a pending contract —
`deal` is either; both carry the same input and derived columns.
"""

from decimal import Decimal
from fractions import Fraction

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.money import to_rappen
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


def _cost_basis_from_snapshot(snapshot: dict) -> Decimal | None:
    """The car's acquisition cost feeding the margin, NET of the fiktiver
    Vorsteuerabzug (Art. 28a MWSTG; KAN-25) — a credit the dealer reclaims
    on their VAT return, so it REDUCES the effective cost.
    notionalInputTaxAmount is frozen as a positive amount
    (app.inventory.services.pricing.get_stock_item_pricing's own contract);
    subtracting it here, never adding it, is the sign KAN-25 got right.

    KAN-920 (Anto, 2026-12-03, Q2 = B; ADR-254): the cost is the
    Einstandspreis plus every Wagenbuch `landed_cost` line (frozen as
    `landedCostTotal`) — the purchase dialog's «Nebenkosten» and every cost
    line booked by hand — so the margin is no longer computed on the purchase
    price alone. No purchase booked: no cost basis, as before.

    A snapshot frozen before KAN-920 carries `landedCost`, the stock item's
    single figure (the whole acquisition cost, purchase price included) and
    no `landedCostTotal`: it keeps the basis it was frozen with — that figure
    when one was recorded, else the purchase price — so no frozen offer or
    contract changes its margin (ADR-041). KAN-71: either way the credit is
    owed, whether or not a landed cost was recorded.
    """

    notional_input_tax = snapshot.get("notionalInputTaxAmount")
    credit = Decimal(notional_input_tax) if notional_input_tax is not None else Decimal(0)
    purchase_price = snapshot.get("purchasePrice")

    if "landedCostTotal" in snapshot:
        if purchase_price is None:
            return None
        landed_cost_total = snapshot.get("landedCostTotal")
        extra = Decimal(landed_cost_total) if landed_cost_total is not None else Decimal(0)
        return Decimal(purchase_price) + extra - credit

    legacy_landed_cost = snapshot.get("landedCost")
    if legacy_landed_cost is not None:
        return Decimal(legacy_landed_cost) - credit
    return Decimal(purchase_price) - credit if purchase_price is not None else None


def build_up(db: Session, *, deal: PricedDeal) -> dict:
    # A manual configuration's price is a plain mutable field the seller
    # types directly (no live catalogue source to freeze against, unlike
    # a stock vehicle) — see app/sales/models/offer.py's own comment on
    # manual_base_price. A stock vehicle's price comes from the FROZEN
    # snapshot only, never live stock data (ADR-041).
    if deal.vehicle_source == "manual":
        base_price = deal.manual_base_price or Decimal(0)
        cost_basis = None
    else:
        snapshot = deal.vehicle_snapshot or {}
        base_price = Decimal(snapshot["basePrice"]) if snapshot.get("basePrice") is not None else Decimal(0)
        cost_basis = _cost_basis_from_snapshot(snapshot)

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

    margin = (gross_price - cost_basis) if cost_basis is not None else None

    return {
        "basePrice": base_price,
        "optionsTotal": options_total,
        "listPrice": list_price,
        "accessoriesTotal": accessories_total,
        "totalBeforeDiscount": total_before_discount,
        "discountAmount": discount_amount,
        "grossPrice": gross_price,
        "costBasis": cost_basis,
        "margin": margin,
    }


def apply_build_up(db: Session, *, deal: PricedDeal) -> None:
    """Materializes build_up()'s result onto the offer's or contract's own
    columns — what the grid and this row itself display. Does not commit;
    the caller (update_offer, update_contract, …) owns the transaction.
    Refuses a price that leaves a contract's deposit above «Zu bezahlen»
    (KAN-1376).
    """

    result = build_up(db, deal=deal)
    deal.base_price = result["basePrice"]
    deal.options_total = result["optionsTotal"]
    deal.list_price = result["listPrice"]
    deal.accessories_total = result["accessoriesTotal"]
    deal.total_before_discount = result["totalBeforeDiscount"]
    deal.discount_amount = result["discountAmount"]
    deal.gross_price = result["grossPrice"]
    deal.cost_basis = result["costBasis"]
    deal.margin = result["margin"]
    # WP-8 PR-5 — "Zu bezahlen" (confirmed live), recomputed here too so a
    # pricing change (a new discount) keeps payable in sync without the
    # trade-in container needing to be touched again.
    deal.payable = deal.gross_price - (deal.trade_in_value or Decimal(0))
    require_deposit_within_payable(deal)
