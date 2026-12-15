"""WP-7 PR-9 (ADR-066/ADR-048) — Stock reads the denormalized pointer.

It is written in two ways, both through `apply_valuation_ref`:
- KAN-101: `pipeline.handle_sales_contract_confirmed` sets it in the same
  transaction that creates a trade-in's pipeline stock item — the item
  does not exist when Sales confirms the contract, so no Sales call could
  target it;
- `set_valuation_ref` (WP-8 PR-5) — Pattern B (ADR-047, own commit), for a
  caller in another context. No production code calls it yet.
"""

import datetime as dt
import uuid
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy.orm import Session

from app.core.idempotency import find_cached_response, store_response
from app.core.private_figures import full_figures
from app.inventory.models.stock_item import StockItem
from app.inventory.schemas.valuation import (
    StockItemValuationList,
    StockItemValuationRead,
    ValuationDeltaRead,
    ValuationRefRead,
)
from app.inventory.services.stock_item import get_stock_item_or_404
from app.platform.public import get_group_display_labels
from app.valuation.public import CarValuation, list_valuations_for_car

_PERCENT_STEP = Decimal("0.1")


def get_valuation_ref(db: Session, *, tenant_id: uuid.UUID, stock_item_id: uuid.UUID) -> ValuationRefRead:
    item = get_stock_item_or_404(db, tenant_id, stock_item_id)
    return ValuationRefRead(
        valuation_id=item.valuation_ref_id,
        amount=item.valuation_ref_amount,
        valued_at=item.valuation_ref_valued_at,
        source=item.valuation_ref_source,
    )


def list_stock_item_valuations(
    db: Session, *, tenant_id: uuid.UUID, group_id: uuid.UUID, stock_item_id: uuid.UUID
) -> StockItemValuationList:
    """KAN-927 PR-2 (PRD-Stock FR-I-16): the car's valuations, newest first,
    read through `valuation.public` — the car is named by what Stock holds
    of it (vehicle-mdm record, VIN, configuration, and its own pointer).
    Another Betrieb's stock item is 404 (rule 7); valuation answers only the
    Betrieb's own valuations (ADR-029). The newest is current, and carries
    its delta against the previous one, in CHF and %."""

    item = get_stock_item_or_404(db, tenant_id, stock_item_id)
    rows = list_valuations_for_car(
        db,
        tenant_id=tenant_id,
        vehicle_id=item.vehicle_id,
        vin=item.vin,
        configuration_id=item.configuration_id,
        valuation_ids={item.valuation_ref_id} if item.valuation_ref_id is not None else set(),
    )
    user_ids = {row.created_by for row in rows if row.created_by is not None}
    _, users = (
        get_group_display_labels(db, group_id=group_id, dealership_id=tenant_id, dealership_ids=set(), user_ids=user_ids)
        if user_ids
        else ({}, {})
    )
    items = [
        StockItemValuationRead(
            valuation_id=row.id,
            valuation_number=row.valuation_number,
            created_at=row.created_at,
            created_by=row.created_by,
            created_by_label=users.get(row.created_by) if row.created_by is not None else None,
            source=row.source,
            final_offer=row.final_offer,
            status=row.status,
            is_current=index == 0,
        )
        for index, row in enumerate(rows)
    ]
    return StockItemValuationList(items=items, current_delta=valuation_delta(rows[0], rows[1]) if len(rows) > 1 else None)


def valuation_delta(current: CarValuation, previous: CarValuation) -> ValuationDeltaRead:
    """The current figure minus the previous; the percentage of the previous
    figure, half up to one decimal, none when the previous figure is zero."""

    amount = current.final_offer - previous.final_offer
    percent = (
        (amount * 100 / previous.final_offer).quantize(_PERCENT_STEP, rounding=ROUND_HALF_UP)
        if previous.final_offer != 0
        else None
    )
    return ValuationDeltaRead(amount=amount, percent=percent, previous_valuation_id=previous.id)


def apply_valuation_ref(
    item: StockItem, *, valuation_id: uuid.UUID, amount: Decimal, valued_at: dt.datetime, source: str
) -> None:
    """Sets the four pointer columns; the caller flushes and commits."""

    item.valuation_ref_id = valuation_id
    item.valuation_ref_amount = amount
    item.valuation_ref_valued_at = valued_at
    item.valuation_ref_source = source


def set_valuation_ref(
    db: Session,
    *,
    tenant_id: uuid.UUID,
    stock_item_id: uuid.UUID,
    valuation_id: uuid.UUID,
    amount: Decimal,
    valued_at: dt.datetime,
    source: str,
    idempotency_key: str,
) -> ValuationRefRead:
    """Pattern B (own commit) — same idiom as reservation.py's
    reserve/release, since this too is a cross-context write the caller
    must invoke from OUTSIDE its own transaction.
    """

    path = f"inventory.set_valuation_ref:{stock_item_id}"
    # The key is bound to what it was first used with (KAN-280): the same
    # key with another valuation, amount or source is a 409, never a replay
    # of the old pointer. `valued_at` is left out: it is a property of the
    # valuation `valuation_id` names, and a retry that re-reads a clock must
    # still replay.
    request = {"valuationId": str(valuation_id), "amount": f"{amount:.2f}", "source": source}
    cached = find_cached_response(db, tenant_id=tenant_id, key=idempotency_key, path=path, body=request)
    if cached is not None:
        return ValuationRefRead.model_validate(cached.response_body)

    item = get_stock_item_or_404(db, tenant_id, stock_item_id)
    apply_valuation_ref(item, valuation_id=valuation_id, amount=amount, valued_at=valued_at, source=source)
    db.flush()

    result = ValuationRefRead(valuation_id=valuation_id, amount=amount, valued_at=valued_at, source=source)
    with full_figures():  # the kept answer is the figure itself, whoever's request stores it (KAN-872)
        kept = result.model_dump(mode="json")
    store_response(
        db, tenant_id=tenant_id, key=idempotency_key, path=path, body=request,
        response_status=200, response_body=kept,
    )
    db.commit()
    return result
