"""Factory options — one list, two consumers (WP-7 PR-9, FR-I-22)."""

import uuid
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import ConflictError, NotFoundError
from app.inventory.models.stock_item import StockItem, StockItemCondition
from app.inventory.models.stock_item_option import StockItemOption
from app.inventory.schemas.pricing import OptionInput
from app.inventory.services import commercial_change
from app.inventory.services.ledger import landed_cost_total
from app.inventory.services.price_rules import refuse_price_not_positive
from app.inventory.services.stock_item import get_stock_item_or_404
from app.vehicle.public import get_configuration_for_host

# Itemised only where condition is new/tagesz/demo — never a used car
# (avoids inviting per-line discount negotiation on a used-car deal).
ITEMIZABLE_CONDITIONS = frozenset({StockItemCondition.NEW, StockItemCondition.TAGESZ, StockItemCondition.DEMO})


def list_options(db: Session, *, tenant_id: uuid.UUID, stock_item_id: uuid.UUID) -> list[StockItemOption]:
    return list(
        db.scalars(
            select(StockItemOption).where(
                StockItemOption.tenant_id == tenant_id, StockItemOption.stock_item_id == stock_item_id
            )
        ).all()
    )


def set_options(
    db: Session, *, item: StockItem, base_price: Decimal, options: list[OptionInput], actor_id: uuid.UUID | None
) -> StockItem:
    if options and item.condition not in ITEMIZABLE_CONDITIONS:
        raise ConflictError(
            f"Factory options may only be itemised on new/tagesz/demo stock, not '{item.condition.value}'.",
            details={"stockItemId": str(item.id), "condition": item.condition.value},
        )

    # KAN-920: the base price is the list price's foundation — above zero.
    refuse_price_not_positive(base_price, field="basePrice")
    # KAN-553 (ADR-115): the pricing dialog's change reaches open offers.
    commercial_before = commercial_change.commercial_state(db, item)
    existing = list_options(db, tenant_id=item.tenant_id, stock_item_id=item.id)
    for row in existing:
        db.delete(row)
    db.flush()

    for option in options:
        db.add(
            StockItemOption(
                tenant_id=item.tenant_id,
                stock_item_id=item.id,
                code=option.code,
                label=option.label,
                price=option.price,
                equipment_code=option.equipment_code,
            )
        )

    item.base_price = base_price
    # listPrice = basePrice + Σ options[].price when options exist — the
    # plain typed-value listPrice stands alone for the ordinary used-car
    # case (FR-I-22).
    item.list_price = base_price + sum((o.price for o in options), Decimal(0))
    item.updated_by = actor_id
    item.version += 1
    commercial_change.publish_if_changed(db, item=item, before=commercial_before, actor_id=actor_id)
    db.commit()
    db.refresh(item)
    return item


def marketplace_equipment_codes(options: list[StockItemOption]) -> list[str]:
    """The other consumer of the same list (ADR-062) — a car cannot be
    advertised with equipment it is not priced with."""

    return [o.equipment_code for o in options if o.equipment_code is not None]


def _option_texts_by_code(db: Session, item: StockItem) -> dict[str, dict[str, str]]:
    """KAN-665 — the identAPI's four texts of each option the stock item's
    configuration names, by option code, read through `vehicle.public`
    (never from the client, ADR-044: as delivered). Empty without a
    configuration, and for a configuration line the provider gave no texts
    (a hand-typed option, colour, wheels): the option's one `label` then
    serves every language, as on a configured car (KAN-595)."""

    if item.configuration_id is None:
        return {}
    try:
        host = get_configuration_for_host(db, tenant_id=item.tenant_id, configuration_id=item.configuration_id)
    except NotFoundError:
        # The reconciliation check reports a stock item naming no configuration;
        # its price still reads, in one text.
        return {}
    return {
        line.code: dict(line.labels) for line in host.price_lines if line.kind == "option" and line.code and line.labels
    }


def get_stock_item_pricing(db: Session, *, tenant_id: uuid.UUID, stock_item_id: uuid.UUID) -> dict:
    """WP-8 PR-3 — the read surface `app.inventory.public.get_stock_item_pricing`
    exposes to Sales for its own offer pricing build-up (ADR-041's frozen
    snapshot is taken from exactly this dict, once, at freeze time — never
    a live ORM object, matching app.vehicle.public.get_vehicle_equipment's
    own "plain dict, not an ORM row" posture so Sales cannot hold or
    mutate an inventory object).

    `purchasePrice` (Einstandspreis) is the one field here Sales must
    never surface to a contact — it feeds only the seller-only margin
    calculation (ADR-049/029), never the printed price build-up.

    KAN-25: the `notionalInputTax*` fields (Art. 28a MWSTG) are read
    straight off the stock item, unchanged — no sign applied here.
    KAN-920 (Anto, 2026-12-03, Q2 = B; ADR-254): `landedCostTotal` is the
    sum of the car's Wagenbuch `landed_cost` lines (the purchase dialog's
    «Nebenkosten» and every one booked by hand; a storno's counter-entries
    net theirs out), CHF 0 when there is none. It replaces `landedCost`,
    the stock item's single figure, now retired. Sales' margin takes
    Einstandspreis + landedCostTotal − credit as its cost basis. `notionalInputTaxAmount` is stored as a positive CREDIT
    amount; it is the caller's job (app.sales.services.pricing.build_up)
    to subtract it from landed cost, never add it. Stock's own cost basis for the
    car page (KAN-1265 PR 4) is `services/margin.py::cost_basis`, over the same
    landed-cost sum (`ledger.landed_cost_totals`); what Sales receives here is
    unchanged. Same visibility
    posture as purchasePrice: entity-private (ADR-029), absent from
    StockItemGroupRead (tests/inventory/test_inventory_group_listing.py asserts
    this by name).
    """

    item = get_stock_item_or_404(db, tenant_id, stock_item_id)
    options = list_options(db, tenant_id=tenant_id, stock_item_id=stock_item_id)
    # KAN-62: base_price is set ONLY by set_options() above, which itself
    # refuses any condition outside ITEMIZABLE_CONDITIONS (new/tagesz/demo)
    # — a used stock item can never go through it, so base_price is not
    # just usually unset for the ordinary used-car case, it is structurally
    # unreachable. The model's own comment already documents the intended
    # fallback ("listPrice stands alone... for the ordinary used-car case,
    # no options"); it was never implemented, so every plain used car froze
    # a permanent CHF 0 offer price. effective_price is preferred over
    # list_price when both are set, matching DetailsTab.tsx's own "current
    # asking price" treatment (list_price shown only as a struck-through
    # reference once they diverge). Only applies with no options — when
    # options exist, base_price really is the foundational number they're
    # added on top of, and there's nothing honest to fall back to.
    texts = _option_texts_by_code(db, item) if options else {}
    base_price = item.base_price
    if base_price is None and not options:
        base_price = item.effective_price if item.effective_price is not None else item.list_price
    return {
        # KAN-157: the stock number, rule 2's label for the offer's and the
        # contract's stock_item_id — read with the price the offer freezes
        # anyway, so no new hop (rule 11).
        "stockNumber": item.stock_number,
        # KAN-1167: the car's name, a fact Stock owns (its configuration's label, ADR-117 (2)):
        # Sales copies it onto the deal when the car is chosen, never the client's text.
        "vehicleLabel": item.vehicle_label,
        "basePrice": base_price,
        "listPrice": item.list_price,
        "effectivePrice": item.effective_price,
        "purchasePrice": item.purchase_price,
        "landedCostTotal": landed_cost_total(db, item=item),
        "notionalInputTaxApplicable": item.notional_input_tax_applicable,
        "notionalInputTaxRate": item.notional_input_tax_rate,
        "notionalInputTaxAmount": item.notional_input_tax_amount,
        "condition": item.condition.value,
        # KAN-665: `labels` — the option's four texts from the configuration
        # ({} when it has none); `label` stays the one text it was priced with.
        "options": [
            {"code": o.code, "label": o.label, "price": o.price, "labels": texts.get(o.code, {})} for o in options
        ],
    }
